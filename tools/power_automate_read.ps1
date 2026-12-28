param([switch]$ExistingOnly)
$ErrorActionPreference='Stop'
$folder=Join-Path $env:LOCALAPPDATA 'Uvyazka/power-platform'
$cfg=Get-Content "$folder/profile.json" -Raw -Encoding UTF8|ConvertFrom-Json
$envId=$cfg.environment
if($envId -notmatch '^Default-[a-fA-F0-9-]{36}$'){throw 'Expected default environment'}
$modulePath=Join-Path $folder 'Microsoft.PowerApps.PowerShell/1.0.50'
foreach($file in 'Microsoft.Identity.Client.dll','Microsoft.PowerApps.AuthModule.psm1','Microsoft.PowerApps.RestClientModule.psm1'){
 $path=Join-Path $modulePath $file
 $sig=Get-AuthenticodeSignature $path
 if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,'){throw 'Invalid Power Apps module signature'}
 if($file.EndsWith('.psm1')){Import-Module $path -DisableNameChecking}
}
Add-PowerAppsAccount -Endpoint prod -Audience "https://service.flow.microsoft.com/" -TenantID $envId.Substring(8) |Out-Null
if(!$global:currentSession.loggedIn -or $global:currentSession.tenantId -ne $envId.Substring(8) -or $cfg.account -notin @($global:currentSession.upn,$global:currentSession.msalAccount.Username)){throw 'Invalid profile'}
$pa="$folder/node_modules/.bin/pa.cmd"
$list=(& $pa connection list -e $envId --json --non-interactive --no-color|Out-String|ConvertFrom-Json).items
$root="https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/environments/$envId/flows"
function Invoke-FlowCheck($url,$method='GET',$data=$null){
 $ret=InvokeApi -Method $method -Route $url -Body $data
 if($ret.StatusCode -ge 400){throw "HTTP $($ret.StatusCode) $($ret.Error.Code)"}
 return $ret
}

$cfg=Get-Content "$env:LOCALAPPDATA/Uvyazka/power-platform/profile.json" -Raw|ConvertFrom-Json
function New-ReadDefinition {
 $references=@{}
 $actions=@{}
 foreach($s in 'teams','planner'){
  $id="shared_$s"
  $conn=$cfg.connections.$id
  if(!($list|Where-Object {$_.name -eq $conn -and $_.properties.statuses.status -contains 'Connected' -and $_.properties.accountName -eq $cfg.account})){throw "No active connection for $s"}
  $references[$id]=@{connectionName=$conn;source='Embedded';id="/providers/Microsoft.PowerApps/apis/$id";apiName=$id}
  $op=if($s -eq 'teams'){'GetAllTeams'}else{'ListMyPlans_V2'}
  $actions[$s]=@{type='OpenApiConnection';inputs=@{host=@{apiId="/providers/Microsoft.PowerApps/apis/$id";connectionName=$id;operationId=$op};parameters=@{};authentication="@parameters('`$authentication')"};runAfter=@{}}
 }
 $def=@{'$schema'='https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#';contentVersion='1.0.0.0';parameters=@{'$connections'=@{defaultValue=@{};type='Object'};'$authentication'=@{defaultValue=@{};type='SecureObject'}};triggers=@{manual=@{type='Request';kind='Button';inputs=@{schema=@{type='object';properties=@{};required=@()}}}};actions=$actions;outputs=@{}}
 return @{properties=@{displayName='Uvyazka - Teams and Planner (read only)';definition=$def;connectionReferences=$references;state='Started'}}
}
$spec=New-ReadDefinition


$binding="$env:LOCALAPPDATA/Uvyazka/power-platform/flow.json"
if(Test-Path $binding){
 $saved=Get-Content $binding -Raw|ConvertFrom-Json
 if($saved.environment -ne $cfg.environment -or $saved.id -notmatch '^[a-f0-9-]{36}$'){throw 'Invalid flow binding'}
 $base="$root/$($saved.id)"
 $created=Invoke-FlowCheck "$($base)?api-version=2016-11-01"
}else{
 if($ExistingOnly){throw 'Cloud flow setup required'}
 $flows=Invoke-FlowCheck "$($root)?api-version=2016-11-01"
 if(!$flows -or $flows.StatusCode -ge 400 -or $null -eq $flows.value){throw 'Flow list unavailable'}
 if($flows.value|Where-Object {$_.properties.displayName -eq $spec.properties.displayName}){throw 'Name in use; no changes made'}
 $created=Invoke-FlowCheck "$($root)?api-version=2016-11-01" POST $spec
 if($created.name -notmatch '^[a-f0-9-]{36}$'){throw 'No flow id'}
 $base="$root/$($created.name)"
 @{id=$created.name;environment=$envId}|ConvertTo-Json|Set-Content $binding -Encoding UTF8
 "Created $($created.name)"
}
function Get-UvyazkaRun {
 $runs=Invoke-FlowCheck "$base/runs?api-version=2016-11-01"
 if(!$runs.value){'No run found';return}
 $run=$runs.value[0]
 $rid=$run.name
 "Run $($run.properties.status)"
 if($run.properties.status -ne 'Succeeded'){return}
 $full=Invoke-FlowCheck "$base/runs/$($rid)?api-version=2016-11-01&`$expand=properties/actions"
 $result=@{environment=$cfg.environment;account=$cfg.account;connections=$cfg.connections;flow=$created.name;stamp=$run.properties.endTime;run=$rid}
 foreach($s in 'teams','planner'){
  $action=$full.properties.actions.$s
  if($action.status -ne 'Succeeded'){throw 'Action unavailable'}
  $link=[uri]$action.outputsLink.uri
  if(!$link -or $link.Scheme -ne 'https' -or $link.Host -notmatch '\.(environment\.api\.powerplatformusercontent\.com|logic\.azure\.com|api\.powerplatform\.com|api\.flow\.microsoft\.com)$'){throw 'Output not available on Microsoft flow host'}
  try{$out=Invoke-RestMethod -Uri $link -MaximumRedirection 0 -TimeoutSec 30 -UseBasicParsing}catch{throw 'Unable to retrieve action data'}
  if($out.statusCode -ne 200 -or $null -eq $out.body.value){throw 'Missing service response'}
  $result[$s]=@($out.body.value|ForEach-Object {
    $label=if($s -eq 'teams'){$_.displayName}else{$_.title}
    if(!$_.id -or !$label){throw 'Missing identifier or name'}
    @{id=$_.id;name=$label}
  })
  $result["$($s)_partial"]=[bool]$out.body.'@odata.nextLink'
  "$s count $($result[$s].Count)"
 }
 $file="$env:LOCALAPPDATA/Uvyazka/power-platform/snapshot.json"
 $result|ConvertTo-Json -Depth 6|Set-Content "$file.new" -Encoding UTF8
 Move-Item -LiteralPath "$file.new" -Destination $file -Force
 "Plan 1: $(@($result.planner|Where-Object {$_.name -eq '1'}).Count)"
}
if($created.properties.displayName -ne $spec.properties.displayName){throw 'Unexpected flow'}
$inspect=Invoke-FlowCheck "$($base)?api-version=2016-11-01"
$definition=$inspect.properties.definition
if(@($definition.actions.PSObject.Properties.Name).Count -ne 2 -or $definition.triggers.manual.kind -ne 'Button'){throw 'Flow definition changed'}
foreach($s in 'teams','planner'){
 $a=$definition.actions.$s
 if($a.type -ne 'OpenApiConnection' -or $a.inputs.host.operationId -ne $spec.properties.definition.actions.$s.inputs.host.operationId -or $a.inputs.host.apiId -ne $spec.properties.definition.actions.$s.inputs.host.apiId){throw 'Unexpected action'}
}
$started=[DateTimeOffset]::UtcNow
$null=Invoke-FlowCheck "$base/triggers/manual/run?api-version=2016-11-01" POST @{}
for($i=0;$i -lt 12;$i++){
 Start-Sleep -Seconds 5
 $runs=Invoke-FlowCheck "$base/runs?api-version=2016-11-01"
 if($runs.value -and [DateTimeOffset]$runs.value[0].properties.startTime -ge $started.AddSeconds(-5) -and $runs.value[0].properties.status -notin 'Running','Waiting'){
  Get-UvyazkaRun
  return
 }
}
throw 'Check the cloud flow run history before retrying'

import {strToU8,zipSync} from 'fflate';
import {gostColumns} from './gost-settings.ts';
import type {GostPage,DrawingCommand} from './gost-drawing.ts';

const xmlHeader='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const W='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const twip=(mm:number)=>Math.round(mm*1440/25.4);
const pt=(mm:number)=>mm*72/25.4;
const escape=(s:string)=>s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]!));

function paragraph(lines:string[],size:number,align:string, lineHeight:number, underline=false){
 const sz=Math.round(pt(size)*2);
 return `<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="${twip(lineHeight)}" w:lineRule="exact"/><w:jc w:val="${align}"/></w:pPr><w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/><w:sz w:val="${sz}"/>${underline?'<w:u w:val="single"/>':''}</w:rPr>${lines.map(text=>`<w:t xml:space="preserve">${escape(text)}</w:t>`).join('<w:br/>')}</w:r></w:p>`;
}

function stampCommand(command:DrawingCommand,index:number){
 if(command.kind==='line')return `<v:line id="line${index}" from="${twip(command.x)},${twip(command.y)}" to="${twip(command.x2)},${twip(command.y2)}" strokeweight="${pt(command.width)}pt"/>`;
 if(!command.text)return '';
 const {x,y,text,size,align,angle}=command;
 // A textbox per stamp caption keeps the fields editable in Word.
 const lineHeight=size*1.3;
 const width=angle?lineHeight:align==='center'?Math.min(116,2*Math.min(x,420-x)):align==='right'?Math.min(116,x):420-x;
 const height=angle?24:lineHeight;
 const left=align==='center'?x-width/2:align==='right'?x-width:x;
 const top=angle?y-height/2:y-size;
 const flow=angle?' style="layout-flow:vertical;mso-layout-flow-alt:bottom-to-top"':'';
 return `<v:rect id="text${index}" style="position:absolute;left:${twip(left)};top:${twip(top)};width:${twip(width)};height:${twip(height)}" filled="f" stroked="f"><v:textbox inset="0,0,0,0"${flow}><w:txbxContent>${paragraph([text],size,align,lineHeight)}</w:txbxContent></v:textbox></v:rect>`;
}

function wordPage(page:GostPage){
 const decoration=[...page.commands.slice(0,4),...page.commands.slice(page.stampIndex)];
 const anchor=`<w:p><w:pPr>${page.number>1?'<w:pageBreakBefore/>':''}<w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/></w:pPr><w:r><w:pict><v:group id="sheet${page.number}" coordorigin="0,0" coordsize="${twip(420)},${twip(297)}" style="position:absolute;left:0pt;top:0pt;width:${pt(420)}pt;height:${pt(297)}pt;z-index:-1;mso-position-horizontal-relative:page;mso-position-vertical-relative:page"><w10:wrap type="none"/>${decoration.map((c,i)=>stampCommand(c,page.number*1000+i)).join('')}</v:group></w:pict></w:r></w:p>`;
 const border=(edge:string)=>`<w:${edge} w:val="single" w:sz="4" w:color="000000"/>`;
 const borders=['top','left','bottom','right','insideH','insideV'].map(border).join('');
 const widths=gostColumns.map(([, ,width])=>twip(width));
 const grid=widths.map(w=>`<w:gridCol w:w="${w}"/>`).join('');
 const rows=page.tableRows.map((row,index)=>{
  const head=index===0;
  const cells=row.lines.map((lines,i)=>{
   const heading=row.section&&i===1;
   const align=head||heading||![1,2,4,8].includes(i)?'center':'left';
   return `<w:tc><w:tcPr><w:tcW w:w="${widths[i]}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>${paragraph(lines,head?2.6:3,align,head?3.5:3.9,heading)}</w:tc>`;
  }).join('');
  return `<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="${twip(row.height)}" w:hRule="exact"/>${head?'<w:tblHeader/>':''}</w:trPr>${cells}</w:tr>`;
 }).join('');
 const total=widths.reduce((n,w)=>n+w,0);
 const margin=(edge:string)=>`<w:${edge} w:w="${twip(1.5)}" w:type="dxa"/>`;
 return anchor+`<w:tbl><w:tblPr><w:tblW w:w="${total}" w:type="dxa"/><w:tblBorders>${borders}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar>${margin('left')}${margin('right')}</w:tblCellMar></w:tblPr><w:tblGrid>${grid}</w:tblGrid>${rows}</w:tbl>`;
}

/** The sheet table is native Word content, with the PDF pagination and exact column widths. */
export function specificationDocx(pages:GostPage[]):Uint8Array{
 const pageSetup=`<w:sectPr><w:pgSz w:w="${twip(420)}" w:h="${twip(297)}" w:orient="landscape"/><w:pgMar w:top="${twip(5)-20}" w:right="${twip(5)}" w:bottom="${twip(5)}" w:left="${twip(20)}" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>`;
 const files={
  '[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
  '_rels/.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
  'word/document.xml':`<w:document xmlns:w="${W}" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w10="urn:schemas-microsoft-com:office:word"><w:body>${pages.map(wordPage).join('')}${pageSetup}</w:body></w:document>`,
 };
 return zipSync(Object.fromEntries(Object.entries(files).map(([name,value])=>[name,strToU8(xmlHeader+value)])));
}

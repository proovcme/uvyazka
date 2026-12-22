// Orthographic overlay of stored Z-up meshes and a revision-pinned drawing.
import {surface} from './site-geometry.js';
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const finite3=p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite);
const half=Math.PI/2;

export function makeFrame(base,first){
  if(!base||!first?.sha256||first.sha256!==base.sheet_hash||first.page!==base.page||
    base.crop!==first.crop||base.source_changed||base.sha256!==first.sha256||base.doc_id!==first.doc_id)
    throw Error('Нет привязки для этой редакции плана. Откройте каталог или проверьте лист.');
  const crop=first.crop.split(',').map(Number),paper=first.paper.split(',').map(Number);
  const [x,y,w,h]=crop,[pw,ph]=paper;
  if(![...crop,...paper,base.east,base.north,base.rotation,base.denominator].every(Number.isFinite)||
     crop.length!==4||paper.length!==2||w<=0||h<=0||x<0||y<0||x+w>pw||y+h>ph||base.denominator<=0)
    throw Error('Проверьте масштаб и рамку листа.');
  const unit=base.denominator*0.0254/72,angle=base.rotation*Math.PI/180;
  const cos=Math.cos(angle),sin=Math.sin(angle);
  const width=w*unit,height=h*unit;
  // XY: metres from the lower left of the crop. No per-model recentering.
  function toPlan(position,factor){
    if(!finite3(position)||!Number.isFinite(factor)||factor<=0)throw Error('Не указаны координаты или единицы.');
    const dx=position[0]*factor-base.east,dy=position[1]*factor-base.north;
    return [dx*cos-dy*sin,dx*sin+dy*cos,position[2]*factor];
  }
  return {width,height,angle,toPlan,crop,paper};
}

function project(camera,W,H){
  const {yaw,pitch,k,tx,ty}=camera;
  const a=Math.cos(yaw),b=Math.sin(yaw),c=Math.cos(pitch),d=Math.sin(pitch);
  return ([x,y,z])=>[W/2+tx+k*(a*x+b*y),H/2+ty+k*((b*x-a*y)*d-z*c),k*(c*(b*x-a*y)+d*z)];
}

export function overview(root,frame,projectId,layers,signal,onChange){
  const canvas=root.querySelector('canvas'),paper=root.querySelector('.sv-paper'),img=paper.querySelector('img');
  const gl=canvas.getContext('webgl2',{alpha:true,antialias:true});
  if(!gl)throw Error('Для сводного плана требуется WebGL 2.');
  const {width:mw,height:mh,crop:[left,top,cw,ch],paper:[pw,ph]}=frame;
  paper.style.width=mw+'px';paper.style.height=mh+'px';
  img.style.cssText=`left:${-100*left/cw}%;top:${-100*top/ch}%;width:${100*pw/cw}%;height:${100*ph/ch}%`;
  const camera={yaw:0,pitch:half,k:1,tx:0,ty:0};
  const center=[mw/2,mh/2,0];
  const pins=[...root.querySelectorAll('[data-xy]')].map(node=>({node,pos:node.dataset.xy.split(',').map(Number)}));
  let redraw=0,labels=true,selected=null,fitAll=true,oldWidth=0,oldHeight=0,showPins=false;
  const auxiliary=[];
  const size=()=>[root.clientWidth,root.clientHeight];
  const centerOn=point=>{
    const [w,h]=size(),[x,y]=project(camera,w,h)(point);
    camera.tx+=w/2-x;camera.ty+=h/2-y;
  };
  function fit(){
    const [w,h]=size();
    const a=Math.abs(Math.cos(camera.yaw)),b=Math.abs(Math.sin(camera.yaw));
    camera.k=Math.max(.02,Math.min((w-34)/(mw*a+mh*b),(h-80)/((mw*b+mh*a)*Math.sin(camera.pitch))));
    centerOn(center);
  }
  function focus(layer){
    if(!layer?.mesh)return;
    layer.visible=true;selected=layer;fitAll=false;
    const [w,h]=size();
    camera.k=Math.min(80,Math.min(w,h)*.82/Math.max(1,layer.mesh.extent*layer.factor));
    centerOn(layer.anchor);onChange();draw();
  }
  function orient(yaw,pitch){
    const [w,h]=size();
    const anchor=selected?.anchor||center;
    const [x,y]=project(camera,w,h)(anchor);
    camera.yaw=yaw;camera.pitch=clamp(pitch,.24,half);
    if(fitAll)fit();
    else{
      const rotated=project(camera,w,h)(anchor);
      camera.tx+=x-rotated[0];camera.ty+=y-rotated[1];
    }
    draw();
  }
  function zoom(factor,x=0,y=0){
    const k=clamp(camera.k*factor,.04,110);
    camera.tx=x+(camera.tx-x)*k/camera.k;camera.ty=y+(camera.ty-y)*k/camera.k;
    camera.k=k;fitAll=false;draw();
  }
  function paint(){
    redraw=0;
    const [w,h]=size();
    if(!w||!h||signal.aborted)return;
    if(fitAll)fit();
    else if(oldWidth&&(oldWidth!==w||oldHeight!==h)){
      camera.tx*=w/oldWidth;camera.ty*=h/oldHeight;
    }
    oldWidth=w;oldHeight=h;
    const {yaw,pitch,k}=camera,projectPoint=project(camera,w,h);
    const a=Math.cos(yaw),b=Math.sin(yaw),c=Math.cos(pitch),d=Math.sin(pitch);
    const [x,y]=projectPoint([0,mh,0]);
    paper.style.transform=`matrix(${k*a},${k*b*d},${-k*b},${k*a*d},${x},${y})`;
    const ratio=Math.min(2,devicePixelRatio);
    const W=Math.round(w*ratio),H=Math.round(h*ratio);
    if(canvas.width!==W||canvas.height!==H){canvas.width=W;canvas.height=H}
    gl.viewport(0,0,W,H);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    const r=Math.cos(yaw-frame.angle),s=Math.sin(yaw-frame.angle);
    const matrix=[r,-s*d,s*c,s,r*d,-r*c,0,c,d];
    const depth=2*Math.hypot(mw,mh)+500;
    const spots=[];
    for(const layer of [...layers,...auxiliary]){
      const label=layer.marker;
      if(label)label.hidden=true;
      if(!layer.visible||!layer.mesh||layer.parent&&!layer.parent.visible)continue;
      const [u,v,z]=projectPoint(layer.anchor);
      const radius=.5*layer.mesh.extent*k*layer.factor;
      if(u+radius<0||u-radius>w||v+radius<0||v-radius>h)continue;
      const f=layer.factor;
      const shift=[u*2/w-1,1-v*2/h,-z/k/depth];
      const units=[2*k*f/w,2*k*f/h,-f/depth];
      const color=layer.color;
      // Give small objects a screen-space outline without joining disconnected pieces.
      if(layer.mesh.extent*f*k<900&&layer.scene.statistics.triangles<120000){
        for(const [ox,oy] of [[-1,0],[1,0],[0,-1],[0,1]]){
          layer.mesh.place(matrix,units,[shift[0]+ox*2/w,shift[1]+oy*2/h,shift[2]+.0002],[...color,1]);
        }
      }
      layer.mesh.place(matrix,units,shift,[...color,layer.kind==='network'?1:.66]);
      if(!label||!labels)continue;
      const point=projectPoint([layer.anchor[0],layer.anchor[1],layer.maxZ]);
      let lx=point[0],ly=point[1]-16;
      if(lx<0||lx>w||ly<0||ly>h)continue;
      lx=clamp(lx,72,w-72);
      while(spots.some(([x,y])=>Math.abs(lx-x)<142&&Math.abs(ly-y)<32))ly-=32;
      label.hidden=false;label.style.left=lx+'px';label.style.top=ly+'px';
      label.style.setProperty('--leader',Math.max(12,v-ly)+'px');
      spots.push([lx,ly]);
    }
    for(const {node,pos} of pins){
      const [u,v]=projectPoint(pos);
      node.hidden=!showPins||u<0||v<0||u>w||v>h;
      if(!node.hidden){node.style.left=u+'px';node.style.top=v+'px'}
    }
    const bar=root.querySelector('.sv-scale');
    const length=[.1,.2,.5,1,2,5,10,20,50,100,200,500,1000].filter(n=>n*k<115).at(-1)||.1;
    bar.style.width=length*k+'px';bar.textContent=length.toLocaleString('ru')+' м';
    root.querySelector('.sv-compass').style.transform=`rotate(${yaw}rad)`;
  }
  function draw(){if(!redraw&&!signal.aborted)redraw=requestAnimationFrame(paint)}
  const observer=new ResizeObserver(draw);observer.observe(root);
  const pointers=new Map();
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,{x:e.clientX,y:e.clientY,rotate:e.button===2||e.shiftKey});
  };
  canvas.onpointermove=e=>{
    const prev=pointers.get(e.pointerId);
    if(!prev)return;
    const dx=e.clientX-prev.x,dy=e.clientY-prev.y;
    if(pointers.size===2){
      const other=[...pointers.values()].find(p=>p!==prev);
      const dist=(x,y)=>Math.max(4,Math.hypot(x-other.x,y-other.y));
      const rect=canvas.getBoundingClientRect();
      zoom(dist(e.clientX,e.clientY)/dist(prev.x,prev.y),(e.clientX+other.x)/2-rect.x-rect.width/2,(e.clientY+other.y)/2-rect.y-rect.height/2);
    }else if(prev.rotate)orient(camera.yaw+dx*.008,camera.pitch+dy*.007);
    else{camera.tx+=dx;camera.ty+=dy;fitAll=false;draw()}
    prev.x=e.clientX;prev.y=e.clientY;
  };
  canvas.onlostpointercapture=canvas.onpointerup=canvas.onpointercancel=e=>pointers.delete(e.pointerId);
  canvas.onwheel=e=>{
    e.preventDefault();const rect=canvas.getBoundingClientRect();
    zoom(e.deltaY<0?1.2:1/1.2,e.clientX-rect.x-rect.width/2,e.clientY-rect.y-rect.height/2);
  };
  canvas.onkeydown=e=>{
    const key=e.key;
    if(key==='0')reset();
    else if(['+','=','-'].includes(key))zoom(key==='-'?.8:1.25);
    else if(key.startsWith('Arrow'))orient(camera.yaw+({ArrowRight:.16,ArrowLeft:-.16}[key]||0),camera.pitch+({ArrowUp:.15,ArrowDown:-.15}[key]||0));
    else return;
    e.preventDefault();
  };
  function reset(){
    fitAll=true;selected=null;camera.yaw=0;camera.pitch=half;fit();draw();
  }
  async function getScene(id){
    const get=async name=>{
      const response=await fetch('/api/construction/'+name+'?'+new URLSearchParams({project_id:projectId,model_id:id}),{signal});
      if(!response.ok)throw Error('Не удалось прочитать сцену.');
      return response;
    };
    return Promise.all([get('model').then(r=>r.json()),get('geometry.bin').then(r=>r.arrayBuffer())]);
  }
  async function load(layer){
    const [model,bytes]=await getScene(layer.scene.model_id);
    if(signal.aborted)return;
    const cs=model.coordinate_system,src=model.source;
    if(model.model_id!==layer.scene.model_id||src.sha256!==layer.scene.source_sha256||cs?.up_axis!=='Z'||
      !finite3(cs?.render_origin_m)||!finite3(cs?.bounds_min_m)||!finite3(cs?.bounds_max_m))throw Error('Проверьте версию и координаты.');
    if(layer.rule&&layer.rule.model_hash!==src.sha256)throw Error('Привязка дана для другой редакции.');
    if(!layer.rule&&src.calibration?.basis==='user_assumption')throw Error('Не подтверждены единицы.');
    const f=layer.factor;
    const mid=frame.toPlan(cs.bounds_min_m.map((v,i)=>(v+cs.bounds_max_m[i])/2),f);
    if(mid[0]<-mw*.05||mid[0]>mw*1.05||mid[1]<-mh*.05||mid[1]>mh*1.05||Math.abs(mid[2])>1000)
      throw Error('За рамкой листа. Проверьте координаты.');
    if(bytes.byteLength!==model.statistics.binary_bytes)throw Error('Получена неполная геометрия.');
    const make=(part,elements)=>{
      const mesh=surface(gl,{elements},bytes);
      part.anchor=frame.toPlan(mesh.center.map((v,i)=>v+cs.render_origin_m[i]),f);
      part.maxZ=cs.bounds_max_m[2]*f;
      part.mesh=mesh;
    };
    const elements=model.elements.filter(el=>el.mesh?.index_count);
    const extra=new Set(layer.kind==='network'?elements.filter(el=>
      /^(транше|земля$|земляные работы|котлован|earthworks|trench|excavation)/i.test(String(el.name||'').trim())):[]);
    if(extra.size&&extra.size<elements.length){
      make(layer,elements.filter(el=>!extra.has(el)));
      const work={scene:layer.scene,factor:f,visible:false,color:[.76,.46,.17],parent:layer,count:extra.size};
      make(work,[...extra]);auxiliary.push(work);layer.earth=work;
    }else make(layer,elements);
    draw();
  }
  async function loadPack(scene){
    const [model,bytes]=await getScene(scene.model_id);
    if(signal.aborted)return;
    const coordinates=model.coordinate_system,origin=coordinates?.render_origin_m;
    if(model.model_id!==scene.model_id||model.source?.sha256!==scene.model_hash||
       model.source?.schema!=='UvyazkaSiteLayerBundle'||coordinates?.up_axis!=='Z'||
       !finite3(origin)||bytes.byteLength!==model.statistics.binary_bytes)
      throw Error('Проверьте редакцию общего пакета.');
    const members=new Map(layers.map(l=>[l.scene.model_id,l]));
    for(const element of model.elements){
      const layer=members.get(element.site_member);
      if(!layer||!layer.visible||element.site_source_sha!==layer.scene.source_sha256)continue;
      const auxiliaryPart=element.site_group==='earthworks';
      if(auxiliaryPart&&!layer.mesh)continue;
      if(!auxiliaryPart&&layer.mesh)continue;
      const part=auxiliaryPart?{scene:layer.scene,factor:1,visible:false,color:[.76,.46,.17],parent:layer,count:element.site_count}:layer;
      const mesh=surface(gl,{elements:[element]},bytes);
      part.anchor=frame.toPlan(mesh.center.map((v,i)=>v+origin[i]),1);
      part.maxZ=element.mesh.bbox_max_m[2];
      part.mesh=mesh;part.factor=1;
      if(auxiliaryPart){auxiliary.push(part);layer.earth=part}
    }
    draw();
  }
  signal.addEventListener('abort',()=>{
    cancelAnimationFrame(redraw);observer.disconnect();
    for(const l of [...layers,...auxiliary])l.mesh?.dispose();
    gl.getExtension('WEBGL_lose_context')?.loseContext();
  },{once:true});
  reset();
  return {load,loadPack,draw,focus,reset,zoom,
    top:()=>orient(0,half),tilt:()=>orient(camera.yaw,.83),
    turn:dir=>orient(camera.yaw+dir*Math.PI/8,camera.pitch),
    labels:checked=>{labels=checked;draw()},pins:checked=>{showPins=checked;draw()}};
}

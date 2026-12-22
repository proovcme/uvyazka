// Orbit a saved viewer mesh in its own local frame. No inference of site coordinates.
const vertex=`#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 tint;
uniform mat3 spin;
uniform vec3 center;
uniform vec3 scale;
uniform vec3 pan;
uniform vec4 accent;
out vec3 local;
out vec3 color;
void main(){
  local=spin*(position-center);
  color=mix(tint,accent.rgb,accent.a);
  gl_Position=vec4(local*scale+pan,1.);
}`;
const fragment=`#version 300 es
precision highp float;
in vec3 local;
in vec3 color;
out vec4 outColor;
void main(){
  vec3 n=normalize(cross(dFdx(local),dFdy(local)));
  float light=0.48+0.52*abs(dot(n,normalize(vec3(.39,.72,.58))));
  outColor=vec4(color*light,1.);
}`;

export function surface(gl,model,bytes){
  const program=gl.createProgram();
  for(const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
    const shader=gl.createShader(type);
    gl.shaderSource(shader,src);gl.compileShader(shader);
    if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error('Не удалось запустить 3D.');
    gl.attachShader(program,shader);gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('Не удалось запустить 3D.');
  gl.useProgram(program);
  const meshes=model.elements.map(e=>e.mesh).filter(m=>m?.index_count&&m.vertex_count);
  const counts=meshes.reduce((a,m)=>[a[0]+m.vertex_count,a[1]+m.index_count],[0,0]);
  if(!counts[0]||!counts[1]||counts[0]*12+counts[1]*4>bytes.byteLength)
    throw Error('Неполный набор геометрии.');
  const pos=new Float32Array(counts[0]*3),rgb=new Uint8Array(pos.length),indices=new Uint32Array(counts[1]);
  const low=[Infinity,Infinity,Infinity],high=low.map(v=>-v);
  let v=0,t=0;
  for(const m of meshes){
    const points=new Float32Array(bytes,m.position_byte_offset,m.vertex_count*3);
    const triangles=new Uint32Array(bytes,m.index_byte_offset,m.index_count);
    pos.set(points,v*3);
    const color=m.styles?.[0]?.color||[.46,.75,.86];
    for(let i=0;i<points.length;i++){
      const a=i%3,value=points[i];
      low[a]=Math.min(low[a],value);high[a]=Math.max(high[a],value);
      rgb[3*v+i]=Math.round(255*Math.min(1,.17+.78*Math.max(0,Number(color[a])||0)));
    }
    for(const n of triangles){
      if(n>=m.vertex_count)throw Error('Повреждены грани модели.');
      indices[t++]=v+n;
    }
    v+=m.vertex_count;
  }
  const center=high.map((a,i)=>(a+low[i])/2),extent=Math.hypot(...high.map((a,i)=>a-low[i]));
  if(!Number.isFinite(extent)||extent<=0)throw Error('Не удалось определить габариты модели.');
  const buffers=[],vao=gl.createVertexArray();
  gl.bindVertexArray(vao);
  for(const [i,array] of [pos,rgb,indices].entries()){
    const buffer=gl.createBuffer(),target=i===2?gl.ELEMENT_ARRAY_BUFFER:gl.ARRAY_BUFFER;
    buffers.push(buffer);gl.bindBuffer(target,buffer);gl.bufferData(target,array,gl.STATIC_DRAW);
    if(i!==2){gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,3,i?gl.UNSIGNED_BYTE:gl.FLOAT,!!i,0,0)}
  }
  const uni=key=>gl.getUniformLocation(program,key);
  const indexCount=indices.length;
  const spin=uni('spin'),scale=uni('scale'),pan=uni('pan'),accent=uni('accent');
  gl.uniform3fv(uni('center'),center);
  gl.enable(gl.DEPTH_TEST);gl.clearColor(0,0,0,0);
  return {
    center,extent,
    place(matrix,units,shift,tint){
      gl.useProgram(program);gl.bindVertexArray(vao);
      gl.uniformMatrix3fv(spin,false,matrix);
      gl.uniform3fv(scale,units);gl.uniform3fv(pan,shift);gl.uniform4fv(accent,tint);
      gl.drawElements(gl.TRIANGLES,indexCount,gl.UNSIGNED_INT,0);
    },
    paint(w,h,yaw,pitch,zoom,x,y){
      const a=Math.cos(yaw),b=Math.sin(yaw),c=Math.cos(pitch),d=Math.sin(pitch);
      gl.viewport(0,0,w,h);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix3fv(spin,false,[a,-b*d,b*c,b,a*d,-a*c,0,c,d]);
      const k=1.94*Math.min(w,h)*zoom/extent;
      gl.uniform3f(scale,k/w,k/h,-1.85/extent);gl.uniform3f(pan,x,y,0);
      gl.drawElements(gl.TRIANGLES,indexCount,gl.UNSIGNED_INT,0);
    },
    dispose(){gl.deleteVertexArray(vao);for(const buffer of buffers)gl.deleteBuffer(buffer);gl.deleteProgram(program)}
  };
}

export async function preview(root,project,scene,signal){
  const canvas=root.querySelector('canvas'),status=root.querySelector('[role=status]');
  const gl=canvas.getContext('webgl2',{alpha:true,antialias:true});
  if(!gl)throw Error('Для просмотра включите WebGL 2 в браузере.');
  let mesh,observer,frame,drag,yaw,pitch,zoom,x,y;
  const reset=()=>{yaw=.64;pitch=.55;zoom=1;x=y=0};
  reset();
  function draw(){
    if(frame||!mesh||signal.aborted)return;
    frame=requestAnimationFrame(()=>{
      frame=0;
      const ratio=Math.min(devicePixelRatio,2);
      const w=Math.round(canvas.clientWidth*ratio),h=Math.round(canvas.clientHeight*ratio);
      if(!w||!h)return;
      if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
      mesh.paint(w,h,yaw,pitch,zoom,x,y);
    });
  }
  signal.addEventListener('abort',()=>{
    cancelAnimationFrame(frame);observer?.disconnect();mesh?.dispose();
    gl.getExtension('WEBGL_lose_context')?.loseContext();
  },{once:true});
  const read=async name=>{
    const params=new URLSearchParams({project_id:project,model_id:scene.model_id});
    const res=await fetch('/api/construction/'+name+'?'+params,{signal});
    if(!res.ok)throw Error('Не удалось прочитать сохранённую сцену.');
    return name==='model'?res.json():res.arrayBuffer();
  };
  const [model,bytes]=await Promise.all([read('model'),read('geometry.bin')]);
  if(signal.aborted)return;
  if(model.model_id!==scene.model_id||model.source.sha256!==scene.source_sha256||
     bytes.byteLength!==model.statistics.binary_bytes)throw Error('Проверьте редакцию и полноту сохранённой сцены.');
  mesh=surface(gl,model,bytes);
  observer=new ResizeObserver(draw);observer.observe(canvas);
  status.hidden=true;
  const scale=factor=>{zoom=Math.min(100,Math.max(.15,zoom*factor));draw()};
  const turn=(dx,dy)=>{yaw+=dx;pitch=Math.max(-1.57,Math.min(1.57,pitch+dy));draw()};
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    drag=[e.clientX,e.clientY,e.shiftKey||e.button!==0];
  };
  canvas.onpointermove=e=>{
    if(!drag)return;
    const dx=e.clientX-drag[0],dy=e.clientY-drag[1];
    if(drag[2]){x+=2*dx/canvas.clientWidth;y-=2*dy/canvas.clientHeight;draw()}
    else turn(dx*.009,dy*.009);
    drag=[e.clientX,e.clientY,drag[2]];
  };
  canvas.onpointercancel=canvas.onlostpointercapture=canvas.onpointerup=()=>{drag=null};
  canvas.onwheel=e=>{e.preventDefault();scale(e.deltaY<0?1.18:1/1.18)};
  canvas.onkeydown=e=>{
    if(e.key==='0'){reset();draw()}
    else if(['+','=','-'].includes(e.key))scale(e.key==='-'?.8:1.25);
    else if(e.key.startsWith('Arrow'))turn(({ArrowLeft:-.12,ArrowRight:.12})[e.key]||0,({ArrowUp:.12,ArrowDown:-.12})[e.key]||0);
    else return;
    e.preventDefault();
  };
  for(const b of root.querySelectorAll('[data-orbit]'))b.onclick=()=>{
    if(b.dataset.orbit==='fit'){reset();draw()}
    else if(b.dataset.orbit==='top'){yaw=0;pitch=Math.PI/2;draw()}
    else scale(+b.dataset.orbit);
  };
  draw();
  return model.source;
}

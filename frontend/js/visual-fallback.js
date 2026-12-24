export function drawTrend(canvas,values,format){
  const frame=canvas.parentElement;
  const tooltip=document.createElement('output');
  tooltip.className='chart-tooltip';
  tooltip.hidden=true;
  frame.append(tooltip);
  let plot;
  const draw=()=>{
    const width=frame.clientWidth,height=frame.clientHeight;
    if(!width||!height)return;
    const ratio=devicePixelRatio||1;
    canvas.width=width*ratio;canvas.height=height*ratio;
    canvas.style.width=width+'px';canvas.style.height=height+'px';
    const ctx=canvas.getContext('2d');ctx.scale(ratio,ratio);
    const numeric=values.map(([,value])=>value).filter(Number.isFinite);
    const max=Math.max(20,Math.ceil(Math.max(...numeric)/20)*20);
    const left=38,right=width-10,top=14,bottom=height-20;
    const x=index=>left+(right-left)*index/Math.max(1,values.length-1);
    const y=value=>bottom-value/max*(bottom-top);
    ctx.font='12px system-ui';ctx.fillStyle='#516678';ctx.strokeStyle='#dbe5ec';
    for(let i=0;i<=4;i++){
      const value=max*i/4,row=y(value);
      ctx.beginPath();ctx.moveTo(left,row);ctx.lineTo(right,row);ctx.stroke();ctx.fillText(String(value),2,row+4);
    }
    ctx.beginPath();ctx.strokeStyle='#0f4c81';ctx.lineWidth=2;
    let connected=false;
    values.forEach(([,value],index)=>{
      if(!Number.isFinite(value)){connected=false;return;}
      if(connected)ctx.lineTo(x(index),y(value));
      else ctx.moveTo(x(index),y(value));
      connected=true;
    });
    ctx.stroke();
    plot={left,right};
  };
  draw();
  const observer=new ResizeObserver(draw);observer.observe(frame);
  canvas.onpointermove=event=>{
    if(!plot)return;
    const index=Math.max(0,Math.min(values.length-1,Math.round(
      (event.offsetX-plot.left)/(plot.right-plot.left)*(values.length-1))));
    tooltip.textContent=format(values[index]);
    tooltip.hidden=false;
  };
  canvas.onpointerleave=()=>{tooltip.hidden=true;};
  return ()=>observer.disconnect();
}

export function coordinatePlot(container,rows,{label,color,detail,dots,notice,list,onSelect,bounds={north:41.5,south:38.7,west:43,east:47}}){
  const output=document.createElement('p');output.className='plot-detail';output.textContent=notice;
  container.replaceChildren();
  const controls=new Map();
  const show=row=>{
    output.textContent=detail(row);
    for(const [id,button] of controls)button.setAttribute('aria-pressed',String(id===row.id));
  };
  for(const row of rows){
    if(row.lat<bounds.south||row.lat>bounds.north||row.lon<bounds.west||row.lon>bounds.east)continue;
    const button=document.createElement('button');
    button.type='button';button.className='plot-point';
    button.style.left=(5+90*(row.lon-bounds.west)/(bounds.east-bounds.west))+'%';
    button.style.top=(5+78*(bounds.north-row.lat)/(bounds.north-bounds.south))+'%';
    button.style.backgroundColor=color(row);
    button.style.color=row.aqi>150?'#fff':'#101c24';
    button.title=label(row);button.setAttribute('aria-label',label(row));
    button.textContent=dots(row);button.onclick=()=>{show(row);onSelect?.(row);};
    container.append(button);controls.set(row.id,button);
  }
  container.classList.add('coordinate-plot');
  container.append(output);
  if(list)list.onclick=event=>{
    const id=event.target.closest('[data-station]')?.dataset.station;
    const row=rows.find(item=>item.id===id);if(row)show(row);
  };
}


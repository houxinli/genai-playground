export function readingContext(segments,index) {
 const at=segments.findIndex(s=>s.index===index);
 return at<0?[]:segments.slice(Math.max(0,at-1),at+2).map(s=>({...s,current:s.index===index}));
}
export function readerWindow(total,requested,size=60) {
 const pages=Math.max(1,Math.ceil(total/size)),page=Math.max(0,Math.min(pages-1,requested));
 const start=page*size,end=Math.min(total,start+size),offset=Math.max(0,start-1);
 return {page,pages,start,end,offset,limit:Math.max(1,Math.min(total,end+1)-offset)};
}
export function readingMode(value,translated) {
 return translated&&["ja","zh","both"].includes(value)?value:"ja";
}
export class TouchTap {
 constructor(){this.cancel();}
 start(e,index){if(e.pointerType!=="touch")return;if(!e.isPrimary){this.cancel();return;}this.down={id:e.pointerId,x:e.clientX,y:e.clientY,index};}
 move(e){if(this.down&&Math.hypot(e.clientX-this.down.x,e.clientY-this.down.y)>10)this.cancel();}
 end(e,index){
  const d=this.down;this.down=null;if(!d||e.pointerType!=="touch"||d.id!==e.pointerId||d.index!==index)return false;
  const n={time:e.timeStamp,x:e.clientX,y:e.clientY,index},p=this.last;this.last=n;
  if(p&&index===p.index&&n.time-p.time>=40&&n.time-p.time<=400&&Math.hypot(n.x-p.x,n.y-p.y)<=24){this.last=null;return true;}
  return false;
 }
 cancel(){this.down=null;this.last=null;}
}

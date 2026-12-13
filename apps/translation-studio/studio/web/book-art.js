// Miniature landscapes. Only the palette and the silhouette depend on a work's ID.
// Names and titles are rendered as ordinary text, never inserted into an SVG or URL.
const inks = [
  ["f2e5c7","ef9758","ce6847","893f38","472c35","f5ba64"],
  ["dfebdf","95c3ae","448c83","206166","113e4a","db6948"],
  ["f5dfd9","e4a6a1","b86378","783e59","412942","ffe3a0"],
  ["182f50","617398","4a5579","253453","101f34","ffdc94"],
  ["efebd6","c4bc76","90954f","4e6944","203d38","e78748"],
  ["e2e9f0","99b8d4","5086af","35567e","1d3356","f09866"],
  ["3b304d","b97882","875370","523852","271d39","ffe6b1"],
  ["f7ecd8","e6be80","cd8155","854734","422e2a","bd4931"],
  ["153d40","51877d","326462","16484a","102e38","f6d392"],
];

const path=(fill,d)=>'<path fill="'+fill+'" d="'+d+'"/>';
const disk=(fill,x,y,r)=>'<circle fill="'+fill+'" cx="'+x+'" cy="'+y+'" r="'+r+'"/>';
const repeat=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join("");
const birds=(ink,x,y)=>'<g transform="translate('+x+' '+y+')" stroke="'+ink+'" stroke-width="1.6" fill="none">'+
  '<path d="M0 4q6-2 10 3q2-6 8-7M23 14q5-1 7 3q1-4 6-5M-4 20q3-1 6 2q2-4 5-4"/></g>';
const water=(color,y)=>repeat(14,i=>path(color,"M"+((i*73)%222-10)+" "+(y+i*6)+"h"+(7+i*9%27)+"l-6 1.5z"));
const tree=(ink,x,y,s)=>'<g transform="translate('+x+' '+y+') scale('+s+')">'+
  path(ink,"M-2 0v-14l-20 3 11-17-7 2 12-20-7 2 10-17-5 1 8-24 8 24-5-1 10 17-7-2 12 20-7-2 11 17-20-3V0Z")+'</g>';

const scenes = [
  // A snow line, a lake, and a single sail.
  ([sky,a,b,c,d,sun])=>disk(sun,161,153,28)+
    path(a,"M0 187l34-18 27 10 43-15 34 18 35-10 43 10v70H0Z")+
    path(b,"M-5 211Q49 184 91 137l17 1q33 45 108 69v34H0Z")+
    path("#fff7de","M64 164l27-27 17 1 25 26-20-11 3 10-15-14-12 19 3-16Z")+
    path(c,"M0 181q37 6 98 36l48 4 64-30v73H0Z")+
    path(a,"M0 222h210v99H0Z")+water(sky,228)+
    path(d,"M0 208q40 3 76 20L0 231Zm210 10-71 14 71-3ZM0 255l88 12 30 13L0 293Zm210 10-120 24-90-3v40h210Z")+
    path("#fff8e6","M136 229l-15 21h15Zm2 3v18h10Z")+path(d,"M118 252h34l-5 4h-23Z")+birds(d,23,138),
  // The last local train on an elevated track.
  ([sky,a,b,c,d,sun])=>disk(sun,58,174,34)+
    path(b,"M0 194l29 6 42-13 29 2 54-28 28 9 33-13v160H0Z")+
    path(c,"M0 195l49 10 18 16 64-23 79-4v118H0Z")+
    path(d,"M0 235h210v11H0Zm32 10h8v70h-8zm123 0h8v70h-8z")+
    repeat(3,i=>'<g transform="translate('+(19+i*58)+' 213)">'+path("#faedcb","M0 19V2L4 0h47l5 5v14Z")+
      path(d,"M0 17h56v3H0Z")+repeat(4,j=>path(c,"M"+(4+13*j)+" 5h9v7h-9Z"))+'</g>')+
    '<path stroke="'+d+'" stroke-width="1.5" fill="none" d="M-5 183q93 28 220-6M32 163v75m-8-62h25m116-14v75m-12-62h26"/>'+
    path(d,"M0 254q58 17 80 31 79-40 140-30v68H0Z")+birds(d,112,143),
  // Beacon on the headland.
  ([sky,a,b,c,d,sun])=>disk(sun,65,158,26)+birds(d,113,131)+
    path(b,"M0 194h210v130H0Z")+water(a,198)+
    path(c,"M0 226q46-20 112-3t112-12v100H0Z")+
    path("#fff7e6","M149 168h13l7 53h-27Z")+path(d,"M143 168h25v4h-25Zm4-16h17v16h-17Zm-3 0 12-10 11 10Z")+
    path(sun,"M150 155h11v10h-11Z")+path(c,"M146 189h19l2 10h-22Z")+
    path(d,"M205 203l-23 4-12 12-28-2-20 14-16 5-18 21-35 6L0 303v15h210Z")+
    path(a,"M0 243q40 18 98-4-26 19-98 10Z"),
  // A path through cedar woods.
  ([sky,a,b,c,d,sun])=>disk(sun,123,151,28)+
    path(b,"M0 171Q65 152 128 203L210 172V320H0Z")+
    repeat(17,i=>tree(c,i*14,221-(i%5)*4,.32+.07*(i%4)))+
    path(c,"M0 194q104 46 210-7v132H0Z")+
    path(a,"M124 211q-38 17 0 23 106 23 6 78H54q134-56 58-73-36-10 12-28Z")+
    repeat(6,i=>tree(d,i*17,249+(i%2)*8,1.6-i*.16))+
    repeat(4,i=>tree(d,210-i*13,258-i*7,1.5-i*.22))+
    path(d,"M0 221l102 46L0 307Zm210 10-54 26 54 31Z")+birds(d,76,122),
  // Ripples and a small boat.
  ([sky,a,b,c,d,sun])=>disk(sun,52,164,31)+birds(d,113,142)+
    path(c,"M0 175l39 14 42-4 21 12 38-20 49-5 28-15v71H0Z")+
    path(b,"M0 192h210v124H0Z")+water(a,194)+
    path(d,"M78 214q34 8 66-3l-11 11H89Z M103 218l4-13h6l4 12Z")+disk(d,110,202,4)+
    path(c,"M0 210q28 1 62 23t71 5q51-29 86-21v100H0Z")+
    repeat(5,i=>'<g transform="translate(0 '+i*13+')">'+
      path(i%2?d:a,"M-8 236q58 25 110 10t120-2v66H-8Z")+'</g>'),
  // Rooftops and lit windows.
  ([sky,a,b,c,d,sun])=>disk(sun,140,158,29)+birds(d,23,153)+
    path(b,"M0 199l35-20 42 25 44-18 33 7 56-18v140H0Z")+
    repeat(12,i=>path(c,"M"+(i*19-5)+" "+(175+((i*71)%39))+"h20v120h-20Z"))+
    repeat(5,i=>'<g transform="translate('+(i*49-20)+' '+(208+((i*31)%43))+')">'+
      path(d,"M0 12h47v96H0Zm-6 3L19-6h7l28 21Z")+
      repeat(3,j=>path(j===i%3?sun:b,"M"+(5+j*14)+" 19h9v14h-9Z"))+'</g>')+
    path(d,"M0 254l82 20 64-23 64 14v60H0Z")+
    '<path d="M0 144q79 68 210 38M0 155q96 60 210 35M54 151v100m-12-88h21" fill="none" stroke="'+d+'" stroke-width="2"/>',
];

const covers=new Map();
export function coverArt(identity) {
  let seed=2166136261;
  for (const letter of identity) seed=Math.imul(seed^letter.charCodeAt(0),16777619)>>>0;
  const palette=seed%inks.length;
  const theme=(seed>>>10)%scenes.length;
  const flip=Boolean(seed&65536);
  const code=palette+"-"+theme+"-"+Number(flip);
  if (!covers.has(code)) {
    const colors=inks[palette].map(hex=>"#"+hex);
    const [sky,horizon]=colors;
    const texture=repeat(12,i=>disk("#ffffff",(i*17+i*i*3)%53,(i*19+i*i)%47,.45+i%3*.22));
    const svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 210 310">'+
      '<defs><linearGradient id="g" x2="0" y2="1"><stop offset=".16" stop-color="'+sky+'"/><stop offset=".76" stop-color="'+horizon+'"/></linearGradient></defs>'+
      '<rect width="210" height="310" fill="url(#g)"/>'+
      '<g transform="'+(flip?"translate(210 0) scale(-1 1)":"")+'">'+scenes[theme](colors)+'</g>'+
      '<defs><pattern id="grain" width="53" height="47" patternUnits="userSpaceOnUse">'+texture+'</pattern></defs>'+
      '<rect width="210" height="310" opacity=".17" fill="url(#grain)"/></svg>';
    covers.set(code,{src:"data:image/svg+xml;charset=utf-8,"+encodeURIComponent(svg),dark:[3,6,8].includes(palette)});
  }
  return covers.get(code);
}

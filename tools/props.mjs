// Things around Wilson, as SVG strings. Small props are centred on 0,0 and about 120 wide, so one drawing serves scenes, badges and emoji.
import {path,st,pf,id} from './wilson.mjs';
export const at=(x,y,k,t,r=0)=>`<g transform="translate(${x},${y}) scale(${k})${r?` rotate(${r})`:''}">${t}</g>`;
export const box=(x,y,w,h,f,s='none',r=8,sw=5)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${f}" stroke="${s}" stroke-width="${s==='none'?0:sw}"/>`;
export const oval=(x,y,rx,ry,f,s='none',sw=5)=>`<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}" fill="${f}" stroke="${s}" stroke-width="${s==='none'?0:sw}"/>`;
export const fade=(a,b,shape,o='x2="0" y2="1"')=>{const k=id();return `<linearGradient id="${k}" ${o}><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient>${shape(`url(#${k})`)}`;};
export const glow=(x,y,r,c,o=.6)=>{const k=id();return `<radialGradient id="${k}"><stop stop-color="${c}" stop-opacity="${o}"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></radialGradient><circle cx="${x}" cy="${y}" r="${r}" fill="url(#${k})"/>`;};
export const clip=(shape,inside)=>{const k=id();return `<clipPath id="${k}">${shape}</clipPath><g clip-path="url(#${k})">${inside}</g>`;};
export const spark=(x,y,k=1,c='#fff3c4')=>`<path transform="translate(${x},${y}) scale(${k})" d="M0,-24 L7,-7 L24,0 L7,7 L0,24 L-7,7 L-24,0 L-7,-7Z" fill="${c}"/>`;
export const moon=(x,y,k=1,c='#ffe9a8')=>`<path transform="translate(${x},${y}) scale(${k})" d="M4,-52 a52,52 0 1 0 46,72 a44,44 0 1 1 -46,-72Z" fill="${c}"/>`;
export const cloud=(x,y,k=1,c='#fff',o=1)=>`<path transform="translate(${x},${y}) scale(${k})" opacity="${o}" d="M-70,24 C-104,24 -104,-16 -70,-16 C-68,-52 -16,-60 0,-32 C18,-50 58,-42 56,-12 C92,-14 94,24 62,24Z" fill="${c}"/>`;
export const dots=(ps,c='#fff',o=.85)=>`<g fill="${c}" opacity="${o}">${ps.map(([x,y,r])=>`<circle cx="${x}" cy="${y}" r="${r}"/>`).join('')}</g>`;
export const plant=(pot='#d9825b',rim='#a3552f')=>path('M0,0 C-10,-50 -60,-70 -74,-112 C-30,-108 -6,-70 0,-30 C-8,-80 -24,-130 4,-168 C28,-130 16,-76 6,-30 C16,-72 40,-104 80,-106 C66,-64 18,-50 8,0Z','#5fae78','#3b7f55')+path('M-40,-6 H48 L38,62 Q4,72 -30,62Z',pot,rim)+box(-46,-14,100,20,pot,rim,6);
export const lamp=(on)=>box(-5,-150,10,290,'#a07b5a')+oval(0,142,40,9,'#8a6647')+path('M-34,-218 H34 L58,-146 H-58Z',on?'#ffe3a0':'#fff0cf','#d9b06a');
export const sofa=(f,s,l)=>path('M-200,30 V-60 Q-200,-110 -150,-110 H150 Q200,-110 200,-60 V30Z',f,s,6)+st('M0,-104 V20',s,5)+box(-188,4,188,56,l,s,18,6)+box(0,4,188,56,l,s,18,6)+path('M-236,-20 Q-236,-54 -204,-54 Q-172,-54 -172,-20 V96 H-236Z',f,s,6)+path('M236,-20 Q236,-54 204,-54 Q172,-54 172,-20 V96 H236Z',f,s,6)+box(-174,58,348,38,f,s,4,6)+box(-222,96,24,18,'#7c5637')+box(198,96,24,18,'#7c5637');
export const window=(view,frame='#fff',s='#cdbfa9')=>box(-140,-120,280,240,frame,s,10,6)+clip('<rect x="-122" y="-102" width="244" height="204"/>',view)+box(-6,-102,12,204,frame)+box(-122,-6,244,12,frame)+box(-156,116,312,20,frame,s,6,5);
export const frame=(w,h,inside,f='#c98f58',s='#8d5c30')=>box(-w/2,-h/2,w,h,'#fffaf0',f,4,12)+box(-w/2-6,-h/2-6,w+12,h+12,'none',s,6,3)+inside;

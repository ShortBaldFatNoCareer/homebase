// Wilson himself: his head, faces, clothes and poses, as SVG strings on an 800x720 page with his feet at (400,690).
export const W='#fbf7ef',WS='#ddd3c5',WL='#b9ab9a', D='#34302f',DS='#6b6260',DL='#1d1a1a', T='#e2d3bf',TS='#b89470',TL='#a08565', G='#b5a89c', K='#171211', P='#f0919d';
export const path=(d,f,s,sw=5)=>`<path d="${d}" fill="${f}" stroke="${s}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/>`;
export const hair=(arr,c,sw=5,o=1)=>arr.map(d=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${sw}" stroke-linecap="round" opacity="${o}"/>`).join('');
// His patches, from photos. Neck, shoulders, chest, belly and feet are white; rump, thighs and the start of his tail are black.
// His left side has a black flank patch, with a white streak over the back between it and the rump and a white tuft at the hip.
// His right side is one long black patch, with white only along the front of the spine and up the front of the thigh.
// Facing you, his right side is on the left of the picture. fur() gives a patch a tufty edge.
const fur=pts=>{const turn=pts.reduce((n,[x,y],i)=>{const [u,v]=pts[(i+1)%pts.length];return n+x*v-u*y;},0),a=turn>0?-6:6;let d=`M${pts[0]}`;for(let i=1;i<pts.length;i++){const [x,y]=pts[i-1],[u,v]=pts[i],n=Math.hypot(u-x,v-y);d+=` Q${((x+u)/2+(v-y)/n*a).toFixed(1)},${((y+v)/2-(u-x)/n*a).toFixed(1)} ${u},${v}`;}return `<path d="${d}Z" fill="${D}"/>`;};
// His ears grow from the top corners of the head, fold over and hang along the cheeks in wavy strands.
// Fill and crown have no line between them; only the outer edge, the tips and a soft inner fold are drawn.
function ear(s,lift){ // right side, mirrored left; hinged on the crown so it never detaches
 const edge='C520,120 550,140 564,172 C572,184 578,202 576,216 C586,232 584,254 586,270 C597,290 594,306 590,316 C596,332 590,350 578,360 C581,366 586,368 591,366 C586,378 574,382 564,378 C560,390 548,395 537,389 C539,384 539,381 538,377 C530,386 516,386 506,378';
 const inner='C502,360 496,346 500,326 C508,298 512,268 506,240 C504,230 502,222 500,216';
 return `<g transform="${s<0?'translate(800,0) scale(-1,1) ':''}rotate(${-lift} 488 130)">`
 +path(`M482,119 ${edge} ${inner} C492,186 476,150 478,118Z`,D,'none',0)
 +`<path d="M482,118 ${edge} ${inner}" fill="none" stroke="${DL}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/>`
 +hair(['M506,142 C540,168 560,214 560,256 C560,284 572,306 564,340','M496,170 C522,204 534,244 530,278 C526,308 540,330 532,358','M548,214 C544,252 558,282 548,314'],DS,5)
 +hair(['M522,150 C546,176 556,204 556,232'],'#948a84',3,.7)+`</g>`;}
function skull(){
 // tousled crown, tufty cheeks
 return path('M262,232 C262,158 316,110 370,106 C374,96 383,91 391,93 C391,98 394,101 399,101 C403,92 413,87 422,91 C420,97 424,103 430,106 C484,110 538,158 538,232 C536,264 530,292 516,316 C522,324 520,332 514,338 C516,346 510,352 502,354 C500,364 490,368 480,368 C460,386 430,394 400,394 C370,394 340,386 320,368 C310,368 300,364 298,354 C290,352 284,346 286,338 C280,332 278,324 284,316 C270,292 264,264 262,232Z',D,DL)
 +hair(['M290,262 C290,290 298,312 312,330','M510,262 C510,290 502,312 488,330','M366,118 C346,122 326,134 314,150','M434,118 C454,122 474,134 486,150'],DS);}
function blaze(){ // fans over the forehead, narrows between the brows, runs down to the nose
 return path('M400,300 C392,270 390,244 384,220 C374,196 352,184 328,186 C336,178 334,170 340,162 C346,166 348,154 356,146 C362,150 364,136 372,130 C378,138 382,126 392,122 C396,132 402,122 410,122 C414,132 420,128 428,132 C432,142 438,142 444,148 C450,158 456,160 460,166 C464,174 466,180 472,186 C448,184 426,196 416,220 C410,244 408,270 400,300Z',W,WL,4)
 +hair(['M356,168 C372,174 384,190 390,214','M378,146 C386,168 392,190 395,212','M401,138 C400,164 402,186 401,214','M426,146 C416,168 410,190 407,212','M446,170 C430,176 418,192 411,214'],WS,4);
}
function muzzle(){ // tan, scruffy
 return path('M400,284 C356,282 318,306 306,342 C300,362 306,376 300,392 C312,388 316,396 322,410 C332,400 340,408 350,424 C360,412 370,418 382,432 C390,420 410,420 418,432 C430,418 440,412 450,424 C460,408 468,400 478,410 C484,396 488,388 500,392 C494,376 500,362 494,342 C482,306 444,282 400,284Z',T,TL,4)
 +path('M400,262 C392,276 372,290 364,306 C380,300 420,300 436,306 C428,290 408,276 400,262Z',W,'none',0)
 +hair(['M340,328 C328,344 324,362 326,378','M362,340 C352,358 350,376 354,392','M460,328 C472,344 476,362 474,378','M438,340 C448,358 450,376 446,392','M318,352 C312,368 314,380 312,386','M482,352 C488,368 486,380 488,386'],TS,6,.8);
}
// Each expression is a pair of eyes, a mouth and how far the ears lift.
export const FACES={sleepy:['closed','smile',0],content:['soft','blep',0],happy:['open','grin',3],zoomies:['squint','laugh',20],
 cosy:['closed','blep',0],proud:['squint','smile',2],joy:['squint','grin',6],wink:['wink','grin',4],love:['hearts','grin',5],stars:['stars','laugh',12],curious:['up','blep',6],wow:['open','laugh',14]};
function eyes(m,[lx,ly]){ const y=248;
 const brow=hair(['M314,210 q22,-18 46,-6','M486,210 q-22,-18 -46,-6'],TS,8,.85);
 if(m==='closed') return brow+hair([`M316,${y} q24,22 50,2`,`M434,${y+2} q26,20 50,-2`],'#f3e7da',8);
 if(m==='squint') return brow+hair([`M314,${y+12} q26,-34 54,2`,`M432,${y+14} q28,-36 54,-2`],'#f3e7da',9);
 const ball=(x,dx=0,dy=0)=>`<ellipse cx="${x}" cy="${y}" rx="29" ry="30" fill="#f6efe6"/><circle cx="${x+dx}" cy="${y+1+dy}" r="25" fill="#5a3824"/><circle cx="${x+dx}" cy="${y+1+dy}" r="17" fill="${K}"/><circle cx="${x+9}" cy="${y-9}" r="8.5" fill="#fff"/><circle cx="${x-8}" cy="${y+11}" r="4" fill="#fff" opacity=".8"/>`;
 if(m==='wink') return brow+ball(342)+hair([`M432,${y+8} q28,-28 54,-2`],'#f3e7da',9);
 if(m==='hearts') return brow+[342,458].map(x=>`<g transform="translate(${x},${y}) scale(1.75)">${pf('M0,17 C-30,-5 -16,-26 0,-10 C16,-26 30,-5 0,17Z','#ff5f86')}<circle cx="-7" cy="-9" r="3" fill="#fff" opacity=".8"/></g>`).join('');
 if(m==='stars') return brow+[342,458].map(x=>`<g transform="translate(${x},${y}) scale(1.9)">${pf('M0,-17 L5,-5 L17,-5 L8,3 L11,16 L0,8 L-11,16 L-8,3 L-17,-5 L-5,-5Z','#ffd34d')}</g>`).join('');
 if(m==='up') return brow+ball(342,3,-7)+ball(458,3,-7);
 const both=ball(342,lx,ly)+ball(458,lx,ly);
 // soft lids and lifted cheeks, for a settled look instead of a stare
 if(m==='soft') return brow+both+[342,458].map(x=>`<path d="M${x-36},${y+6} Q${x-30},${y-34} ${x},${y-34} Q${x+30},${y-34} ${x+36},${y+6} Q${x+24},${y-19} ${x},${y-19} Q${x-24},${y-19} ${x-36},${y+6}Z" fill="${D}"/><path d="M${x-31},${y+1} Q${x-22},${y-19} ${x},${y-19} Q${x+22},${y-19} ${x+31},${y+1}" fill="none" stroke="${DL}" stroke-width="6" stroke-linecap="round"/><path d="M${x-32},${y+36} L${x-32},${y+19} Q${x},${y+31} ${x+32},${y+19} L${x+32},${y+36}Z" fill="${D}"/>`).join('');
 return brow+both;}
function nose(m){
 const n=`<path d="M366,302 q34,-20 68,0 q4,26 -34,40 q-38,-14 -34,-40Z" fill="${K}"/><ellipse cx="386" cy="306" rx="10" ry="5" fill="#fff" opacity=".5"/>`;
 if(m==='blep') return `<path d="M386,358 h28 v14 a14,15 0 0 1 -28,0Z" fill="${P}"/>`+hair(['M400,338 v14','M360,350 q20,20 40,2 q20,18 40,-2'],K,6)+n;
 if(m!=='smile'){const t=m==='laugh'?46:32;return `<path d="M360,352 q20,14 40,-2 q20,16 40,2 q0,50 -40,52 q-40,-2 -40,-52Z" fill="#5f2129"/><path d="M379,374 q21,-14 42,0 v${t} q-21,24 -42,0Z" fill="${P}"/><path d="M400,374 v${t-6}" stroke="#cf6a78" stroke-width="4" stroke-linecap="round"/>`+hair(['M360,352 q20,14 40,-2 q20,16 40,2','M400,338 v12'],K,6)+n;}
 return hair(['M400,338 v14','M364,354 q18,16 36,-2 q18,18 36,2'],K,6)+n;}
function shades(o){return o!=='shades'?'':`<g fill="#8a2be2" stroke="#e9d9ff" stroke-width="6" stroke-linejoin="round"><path d="M296,220 h94 q4,62 -44,64 q-50,-2 -50,-64Z M410,220 h94 q0,62 -50,64 q-48,-2 -44,-64Z"/><path d="M388,230 h24" stroke-width="10"/><path d="M312,232 h26 l-20,28Z M426,232 h26 l-20,28Z" fill="#fff" opacity=".35" stroke="none"/></g>`;}
const HATS={
 flowers:()=>st('M-118,58 Q-84,-22 0,-24 Q84,-22 118,58','#4f9a5a',13)+[[-122,52,1.2,'#fff'],[-96,8,1.35,'#ff9fc0'],[-54,-18,1.4,'#c9a7ff'],[0,-28,1.65,'#ff8f6b'],[54,-18,1.4,'#fff'],[96,8,1.35,'#ffc04d'],[122,52,1.2,'#ff9fc0']].map(([x,y,k,c])=>leaf('#6cb870')(x+16,y-12,k*.7)+flower(c)(x,y,k)).join(''),
 beanie:()=>path('M-122,44 C-140,-86 140,-86 122,44Z','#2f8f9e','#1c5f6b',6)+st('M-62,-30 Q-74,0 -72,30 M0,-46 V30 M62,-30 Q74,0 72,30','#4fb3c1',7)+path('M-134,30 Q0,-8 134,30 Q142,52 132,68 Q0,28 -132,68 Q-142,52 -134,30Z','#f4e6c8','#bda679',6)+st('M-96,30 v18 M-58,22 v18 M-20,17 v18 M20,17 v18 M58,22 v18 M96,30 v18','#d9c69c',6)+path('M-32,-74 q-10,-26 12,-32 q18,-20 38,-4 q26,2 22,26 q8,24 -18,28 q-20,14 -36,0 q-20,-2 -18,-18Z','#ffd98a','#c99c3a',6),
 cowboy:()=>path('M-88,6 C-90,-70 -72,-110 -38,-108 C-20,-106 -12,-92 0,-92 C12,-92 20,-106 38,-108 C72,-110 90,-70 88,6Z','#b9763c','#7c4a20',6)+path('M-86,-22 Q0,2 86,-22 L88,6 Q0,30 -88,6Z','#7c4a20','none',0)+star('#ffd34d')(0,-3,1)+path('M-186,-22 C-160,-46 -132,-14 -88,2 Q0,22 88,2 C132,-14 160,-46 186,-22 C170,34 90,50 0,50 C-90,50 -170,34 -186,-22Z','#cf8b4c','#7c4a20',6),
 wizard:()=>path('M-90,14 C-62,-50 -40,-100 -14,-128 C8,-150 48,-142 70,-114 C48,-122 36,-112 38,-92 C44,-58 66,-24 90,14Z','#4b3fa8','#2c2470',6)+star('#ffd34d')(-26,-34,.95)+star('#ffd34d')(26,-66,.7)+star('#fff3c4')(40,-14,.55)+star('#fff3c4')(-2,-98,.5)+path('M-92,-8 Q0,18 92,-8 L96,14 Q0,38 -96,14Z','#ffd34d','#c98d12',5)+path('M-168,20 C-140,0 -110,10 -94,8 Q0,32 94,8 C110,10 140,0 168,20 C130,56 60,54 0,54 C-60,54 -130,56 -168,20Z','#5a4cc0','#2c2470',6),
 pirate:()=>path('M-164,26 C-150,-20 -110,-84 0,-100 C110,-84 150,-20 164,26 C120,8 60,20 0,28 C-60,20 -120,8 -164,26Z','#2f4a86','#1b2c55',6)+st('M-150,14 C-132,-24 -96,-72 0,-86 C96,-72 132,-24 150,14','#ffd34d',7)+[45,-45].map(a=>`<g transform="translate(0,-28) rotate(${a}) scale(.36)">${bone}</g>`).join('')+`<g transform="translate(0,-30)"><path d="M-19,-4 a19,17 0 0 1 38,0 q0,10 -8,12 v8 h-22 v-8 q-8,-2 -8,-12Z" fill="#fff"/><circle cx="-7" cy="-2" r="4.5" fill="#1b2c55"/><circle cx="7" cy="-2" r="4.5" fill="#1b2c55"/></g>`,
};
// working hats, only for scenes
Object.assign(HATS,{
 chef:()=>path('M-80,-8 C-140,-24 -130,-104 -72,-98 C-54,-148 54,-148 72,-98 C130,-104 140,-24 80,-8Z','#fff','#b9ab9a',6)+st('M-34,-30 L-40,-66 M0,-32 V-72 M34,-30 L40,-66','#ddd3c5',5)+path('M-86,-14 Q0,10 86,-14 L88,26 Q0,50 -88,26Z','#fff','#b9ab9a',6),
 hardhat:()=>path('M-112,24 C-116,-92 116,-92 112,24Z','#ffc83d','#b9800f',6)+path('M-20,-64 Q0,-72 20,-64 L24,20 H-24Z','#ffe08a','#b9800f',5)+path('M-140,18 Q0,-14 140,18 Q148,40 132,44 Q0,14 -132,44 Q-148,40 -140,18Z','#ffb71f','#b9800f',6),
 explorer:()=>path('M-92,10 C-96,-84 96,-84 92,10Z','#d9bd8a','#8a6a3a',6)+path('M-94,-16 Q0,8 94,-16 L94,10 Q0,32 -94,10Z','#8a5a38','none',0)+path('M-156,22 Q0,-16 156,22 Q150,54 116,48 Q0,24 -116,48 Q-150,54 -156,22Z','#e8d0a2','#8a6a3a',6),
 sweatband:()=>path('M-112,30 Q0,-22 112,30 L118,64 Q0,14 -118,64Z','#e5564f','#a5322f',5)+st('M-112,48 Q0,-4 112,48','#fff',7),
});
// Wilson looking over an edge: his body behind it, only his paws on top. y is where his page starts, rim the height of the edge.
export function behind(x,y,k,m,o,rim,edge,front=''){const h=(rim-y)/k+4,put=t=>`<g transform="translate(${x-400*k},${y}) scale(${k})">${t}</g>`;
 return put(sitting(m,o,0,{legs:[],side:0,front,mid:arm(1,[540,h-10],[498,h])+arm(-1,[260,h-10],[302,h])}))+edge+put(paw(302,h)+paw(498,h));}
export const wearHat=o=>`<g transform="translate(400,124)">${HATS[o]()}</g>`;
export const glasses='<g fill="#fff" fill-opacity=".05" stroke="#c98f58" stroke-width="8"><circle cx="340" cy="250" r="49"/><circle cx="460" cy="250" r="49"/><path d="M389,244 q11,-8 22,0" fill="none"/></g>';
export const bone='<path d="M-52,-13 H52 C48,-34 78,-42 84,-22 C104,-22 104,6 84,4 C92,24 62,38 52,15 H-52 C-62,38 -92,24 -84,4 C-104,6 -104,-22 -84,-22 C-78,-42 -48,-34 -52,-13Z" fill="#fff"/>';
function hat(o){
 if(HATS[o]) return `<g transform="translate(400,124)">${HATS[o]()}</g>`;
 if(o==='party') return `<g transform="translate(400,124)"><path d="M-58,6 L0,-112 L58,6 Q0,28 -58,6Z" fill="#ffc94d" stroke="#d99b1c" stroke-width="5" stroke-linejoin="round"/><path d="M-41,-30 L31,-50 M-52,0 L48,-16" stroke="#ef6f8e" stroke-width="11" stroke-linecap="round"/><circle cy="-114" r="17" fill="#ef6f8e"/></g>`;
 if(o==='crown') return `<g transform="translate(400,128)"><path d="M-74,8 L-84,-68 L-39,-30 L0,-86 L39,-30 L84,-68 L74,8 Q0,30 -74,8Z" fill="#ffd15c" stroke="#c98d12" stroke-width="6" stroke-linejoin="round"/><circle cx="-84" cy="-72" r="9" fill="#ef6f8e"/><circle cy="-90" r="10" fill="#5b8def"/><circle cx="84" cy="-72" r="9" fill="#ef6f8e"/><circle cy="-10" r="11" fill="#e2445c"/></g>`; return '';}
// turn: how far his face slides sideways, look: where his eyes point, big: a bigger face for tiny pictures, nap: hats slip when he dozes
export function head(m,o,{turn=0,look=[0,0],big=1,nap=false}={}){const [eye,mouth,l]=FACES[m],far=1-Math.abs(turn)/110;
 const face=blaze()+muzzle()+eyes(eye,look)+nose(mouth)+(nap?'':shades(o)), moved=turn||big!==1?`<g transform="translate(${400+turn},300) scale(${big}) translate(-400,-300)">${face}</g>`:face;
 const near=ear(1,l),back=ear(-1,l);
 return skull()+moved+(turn?`<g transform="translate(296,0) scale(${far},1) translate(-296,0)">${back}</g>`:back)+near+(nap?`<g transform="translate(0,-96)">${shades(o)}</g><g transform="rotate(-13 400 160) translate(-10,4)">${hat(o)}</g>`:hat(o));}
function web(cx,cy,r){const n=7,a=k=>Math.PI*(k/(n-1));let d='';for(let k=0;k<n;k++)d+=`M${cx},${cy} l${r*Math.cos(a(k))},${r*Math.sin(a(k))} `;
 for(const f of [.35,.65,.95])for(let k=0;k<n-1;k++){const p=j=>[cx+r*f*Math.cos(a(j)),cy+r*f*Math.sin(a(j))],q=[cx+r*f*.82*Math.cos(a(k+.5)),cy+r*f*.82*Math.sin(a(k+.5))];d+=`M${p(k)} Q${q} ${p(k+1)} `;}
 return `<path d="${d}" fill="none" stroke="#f1e6fb" stroke-width="3.5" stroke-linecap="round"/>`;}
let uid=0;
export const id=()=>'u'+(uid++);
const ghost=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><path d="M-15,18 V-4 a15,17 0 0 1 30,0 V18 l-7,-6 -8,6 -8,-6Z" fill="#fff"/><circle cx="-5" cy="-3" r="2.6" fill="#222"/><circle cx="6" cy="-3" r="2.6" fill="#222"/></g>`;
export const pumpkin=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><ellipse rx="17" ry="13" fill="#f0772b"/><ellipse rx="8" ry="13" fill="#ff9447"/><path d="M-2,-12 q0,-8 6,-9" stroke="#5d9b45" stroke-width="5" fill="none" stroke-linecap="round"/></g>`;
// ---- his bandanas: [cloth, edge, motifs scattered over it, extra drawing under the motifs]
export const g=(x,y,k,t)=>`<g transform="translate(${x},${y}) scale(${k})">${t}</g>`;
export const st=(d,c,w=4)=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
export const pf=(d,c)=>`<path d="${d}" fill="${c}"/>`;
export const flake=(x,y,k)=>g(x,y,k,[0,60,120].map(a=>`<g transform="rotate(${a})">${st('M0,-17 V17 M-5,-13 L0,-8 L5,-13 M-5,13 L0,8 L5,13','#fff',3.5)}</g>`).join(''));
const tree=(x,y,k)=>g(x,y,k,pf('M0,-20 L10,-6 H5 L14,6 H7 L17,17 H-17 L-7,6 H-14 L-5,-6 H-10Z','#2f8f4e')+'<rect x="-3" y="17" width="6" height="6" fill="#7a4a2b"/><circle cy="-20" r="4" fill="#ffd34d"/><circle cx="-4" cy="4" r="2.5" fill="#fff"/><circle cx="6" cy="11" r="2.5" fill="#fff"/>');
const cane=(x,y,k)=>g(x,y,k,st('M-6,18 V-6 a8,8 0 0 1 16,0','#fff',8)+`<path d="M-6,18 V-6 a8,8 0 0 1 16,0" fill="none" stroke="#e2445c" stroke-width="8" stroke-dasharray="5 6"/>`);
export const star=(c)=>(x,y,k)=>g(x,y,k,pf('M0,-17 L5,-5 L17,-5 L8,3 L11,16 L0,8 L-11,16 L-8,3 L-17,-5 L-5,-5Z',c));
export const heart=(c)=>(x,y,k)=>g(x,y,k,pf('M0,17 C-30,-5 -16,-26 0,-10 C16,-26 30,-5 0,17Z',c));
export const clover=(x,y,k)=>g(x,y,k,[0,120,240].map(a=>`<g transform="rotate(${a})">${pf('M0,0 C-16,-8 -10,-22 0,-15 C10,-22 16,-8 0,0Z','#7ed08a')}</g>`).join('')+st('M0,2 q2,10 7,15','#7ed08a',3.5));
export const flower=(c)=>(x,y,k)=>g(x,y,k,[0,72,144,216,288].map(a=>`<ellipse cy="-10" rx="7" ry="9" fill="${c}" transform="rotate(${a})"/>`).join('')+'<circle r="6" fill="#ffd34d"/>');
const egg=(c,d)=>(x,y,k)=>g(x,y,k,pf('M0,-18 C11,-18 16,-1 16,5 A16,14 0 0 1 -16,5 C-16,-1 -11,-18 0,-18Z',c)+st('M-14,1 l5,-5 5,5 5,-5 5,5 5,-5 3,4',d,3.5));
const melon=(x,y,k)=>g(x,y,k,pf('M-20,-8 H20 A20,20 0 0 1 -20,-8Z','#3f9d57')+pf('M-15,-8 H15 A15,15 0 0 1 -15,-8Z','#ff5d6c')+'<g fill="#3a1a1c"><circle cx="-6" cy="-3" r="1.8"/><circle cx="6" cy="-3" r="1.8"/><circle cy="2" r="1.8"/></g>');
const sun=(x,y,k)=>g(x,y,k,[0,45,90,135].map(a=>`<g transform="rotate(${a})">${st('M0,-18 V-13 M0,18 V13','#ffd34d',4)}</g>`).join('')+'<circle r="9.5" fill="#ffd34d"/>');
export const leaf=(c)=>(x,y,k)=>g(x,y,k,pf('M0,-19 L5,-9 L12,-13 L10,-3 L18,0 L9,6 L11,12 L0,10 L-11,12 L-9,6 L-18,0 L-10,-3 L-12,-13 L-5,-9Z',c)+st('M0,8 V20','#8a4b22',3.5));
const acorn=(x,y,k)=>g(x,y,k,pf('M-10,-2 H10 C10,10 4,14 0,18 C-4,14 -10,10 -10,-2Z','#d99a55')+pf('M-13,-2 C-13,-14 13,-14 13,-2Z','#8a5230')+st('M0,-11 V-17','#8a5230',3.5));
const burst=(c)=>(x,y,k)=>g(x,y,k,[0,30,60,90,120,150].map(a=>`<g transform="rotate(${a})">${st('M0,-17 V-7 M0,17 V7',c,3.5)}</g>`).join(''));
export const print=(x,y,k)=>g(x,y,k,'<g fill="#fff"><path d="M0,0 C10,0 15,9 12,14 C8,19 4,14 0,14 C-4,14 -8,19 -12,14 C-15,9 -10,0 0,0Z"/><ellipse cx="-13" cy="-3" rx="4.5" ry="6"/><ellipse cx="-5" cy="-10" rx="4.5" ry="6.5"/><ellipse cx="5" cy="-10" rx="4.5" ry="6.5"/><ellipse cx="13" cy="-3" rx="4.5" ry="6"/></g>');
const SPOTS=[[318,428,.8],[486,426,.8],[354,464,1],[448,460,.95],[401,492,1.05],[402,535,.7]], DOTS=[[336,446],[466,446],[376,508],[430,506],[384,470],[420,468]];
const scatter=(ms,dot)=>DOTS.map(([x,y])=>`<circle cx="${x}" cy="${y}" r="3.2" fill="${dot}"/>`).join('')+SPOTS.map(([x,y,k],i)=>ms[i%ms.length](x,y,k)).join('');
const stripes=Array.from({length:7},(_,i)=>`<path d="M280,${440+i*20} H520" stroke="#fff" stroke-width="9"/>`).join('');
export const BANDANAS={
 paws:['#6a45b8','#432a80',()=>scatter([print],'#d9c9ff')], // for pictures that don't follow his wardrobe
 bandana:['#5b2a7c','#3a1752',()=>web(402,424,118)],
 halloween:['#2b2350','#17122f',()=>scatter([ghost,ghost,pumpkin,pumpkin,ghost,pumpkin],'#ffcf4a')],
 thanksgiving:['#8a3f24','#5d2815',()=>scatter([leaf('#f2b04a'),leaf('#f2b04a'),pumpkin,pumpkin,leaf('#f7d38a'),acorn],'#f7d38a')],
 christmas:['#b8293d','#7d1626',()=>scatter([cane,cane,tree,tree,flake,tree],'#fff')],
 newyear:['#1e2747','#0f1530',()=>scatter([star('#ffd34d'),star('#ffd34d'),burst('#ff8fb0'),burst('#7fd6ff'),star('#ffe9a3'),burst('#ffd34d')],'#c9d3f5')],
 winter:['#4a86c5','#2c5b8f',()=>scatter([flake],'#dcecfb')],
 valentines:['#f7a8bd','#cf6f8b',()=>scatter([heart('#d92c54'),heart('#d92c54'),heart('#fff'),heart('#d92c54'),heart('#d92c54'),heart('#fff')],'#fff')],
 stpatricks:['#1f7a45','#0f4f2a',()=>scatter([clover],'#ffd34d')],
 spring:['#8fcf9f','#5b9a6c',()=>scatter([flower('#fff'),flower('#fff'),flower('#ff9fc0'),flower('#ffe08a'),flower('#fff'),flower('#ff9fc0')],'#fff')],
 easter:['#b9a5e6','#8671b8',()=>scatter([egg('#ffd0dd','#ff7fa5'),egg('#fff3b8','#f2b04a'),egg('#c8f0dc','#45b083'),egg('#ffd0dd','#ff7fa5'),egg('#fff','#6fa8ff'),egg('#fff3b8','#f2b04a')],'#fff')],
 summer:['#35b6c4','#1d7f8b',()=>scatter([sun,sun,melon,melon,sun,melon],'#fff')],
 july4:['#c22f42','#7d1626',()=>stripes+pf('M282,390 H518 V452 H282Z','#27468f')+[[318,426,.7],[486,424,.7],[360,432,.7],[442,432,.7],[336,446,.45],[466,446,.45]].map(([x,y,k])=>star('#fff')(x,y,k)).join('')],
 fall:['#d9822b','#99561a',()=>scatter([leaf('#a8321f'),leaf('#a8321f'),acorn,leaf('#ffe0a0'),leaf('#a8321f'),acorn],'#ffe9c2')],
};
export function neck(o){
 if(BANDANAS[o]){const [cloth,rim,art]=BANDANAS[o],c='bd'+(uid++),d='M282,396 Q400,446 518,396 L506,430 Q456,480 402,560 Q344,480 294,430Z';return `<clipPath id="${c}"><path d="${d}"/></clipPath>`+path(d,cloth,rim)+`<g clip-path="url(#${c})">${art()}</g><circle cx="400" cy="440" r="15" fill="#d9dde3" stroke="#8d949e" stroke-width="4"/>`;}
 if(o==='bowtie') return `<path d="M394,446 C346,404 312,418 314,452 C312,484 346,494 394,462Z M406,446 C454,404 488,418 486,452 C488,484 454,494 406,462Z" fill="#e2445c" stroke="#9c2438" stroke-width="5" stroke-linejoin="round"/><rect x="384" y="436" width="32" height="36" rx="10" fill="#9c2438"/>`; return '';}
const zig=(x0,x1,ys)=>ys.map((y,i)=>{let d=`M${x0},${y}`;for(let x=x0+18,k=0;x<=x1;x+=18,k++)d+=` L${x},${y+(k%2?0:17)}`;return `<path d="${d}" fill="none" stroke="${i%2?'#ffd98a':'#fff'}" stroke-width="9" stroke-linejoin="round"/>`;}).join('');
export const paw=(x,y)=>path(`M${x-42},${y+20} C${x-52},${y-8} ${x-34},${y-30} ${x-2},${y-30} C${x+34},${y-30} ${x+50},${y-6} ${x+42},${y+20} C${x+30},${y+30} ${x+22},${y+24} ${x+14},${y+30} C${x+4},${y+26} ${x-6},${y+26} ${x-14},${y+30} C${x-24},${y+24} ${x-34},${y+30} ${x-42},${y+20}Z`,G,'#75655b')+hair([`M${x-14},${y+2} v16`,`M${x+12},${y+2} v16`],'#75655b',4);
export const tail=r=>`<g transform="translate(540,560) rotate(${r})">`+patch('M-14,26 C36,30 62,-6 58,-64 C56,-104 84,-132 116,-126 C112,-112 124,-106 138,-104 C130,-92 140,-80 152,-72 C142,-60 146,-44 150,-32 C136,-26 134,-8 130,8 C116,8 108,24 98,36 C84,34 74,46 60,54 C36,58 0,56 -14,26Z',fur([[-30,0],[50,-24],[60,-6],[74,-2],[72,14],[86,22],[80,40],[90,60],[-30,70]]))+hair(['M84,-90 C91,-56 89,-30 80,-8','M112,-88 C119,-48 112,-14 96,8'],WS)+`</g>`;
const TORSO='M318,372 C276,412 262,452 268,486 C254,498 258,520 248,540 C256,556 246,574 252,592 C262,622 300,640 400,642 C500,640 540,622 550,590 C556,572 546,556 552,538 C544,520 546,500 532,486 C538,452 524,412 482,372Z';
// legs: which front legs stand on the ground, 344 and 456. Lift one to hold something with limb().
export function sit(o,legs=[344,456]){let c='t'+(uid++);
 let g=path(TORSO,W,WL)+`<clipPath id="${c}"><path d="${TORSO}"/></clipPath><g clip-path="url(#${c})">`+fur([[200,470],[264,476],[284,488],[288,510],[304,530],[300,552],[312,574],[302,592],[306,612],[284,628],[200,640]])
  +fur([[600,450],[526,452],[510,470],[514,490],[498,510],[508,528],[526,538],[535,547],[532,560],[512,568],[508,584],[494,604],[516,630],[600,650]])+hair(['M258,500 C262,524 260,548 264,574','M546,492 C542,502 542,512 544,522','M540,584 C532,594 530,604 532,614'],DS)+`</g>`
 +hair(['M356,470 q-14,16 -4,34 q8,14 -4,30','M400,500 q-14,16 -4,34 q8,14 -4,30','M444,470 q-14,16 -4,34 q8,14 -4,30'],WS);
 if(o==='sweater'){const d='M318,372 C274,414 256,470 250,556 Q400,606 550,556 C544,470 526,414 482,372Z',k='s'+(uid++);g+=`<clipPath id="${k}"><path d="${d}"/></clipPath>`+path(d,'#3fa37c','#2b7a5b',6)+`<g clip-path="url(#${k})">${zig(236,560,[450,498])}<path d="M244,566 Q400,616 556,566" fill="none" stroke="#2b7a5b" stroke-width="24"/></g>`;}
 // front legs
 const leg=x=>path(`M${x-34},560 C${x-42},590 ${x-34},610 ${x-38},640 L${x+38},640 C${x+34},610 ${x+42},590 ${x+34},560 C${x+16},548 ${x-16},548 ${x-34},560Z`,W,'none',0)+hair([`M${x-34},572 C${x-40},596 ${x-34},612 ${x-37},638`,`M${x+34},572 C${x+40},596 ${x+34},612 ${x+37},638`],WL);
 return g+legs.map(leg).join('')+paw(342,662)+paw(458,662);}
export const ball=(x,y,r=34)=>`<g transform="translate(${x},${y})"><circle r="${r}" fill="#d6ea3a" stroke="#a3b81e" stroke-width="5"/><path d="M${-r*.75},${-r*.6} Q0,0 ${-r*.6},${r*.75} M${r*.75},${-r*.6} Q${r*.1},0 ${r*.6},${r*.75}" fill="none" stroke="#fff" stroke-width="5"/></g>`;
const jumper=(d,x0,x1,ys,w=9)=>{const k=id();return `<clipPath id="${k}"><path d="${d}"/></clipPath>`+path(d,'#3fa37c','#2b7a5b',6)+`<g clip-path="url(#${k})">${zig(x0,x1,ys)}</g>`;};
const patch=(outline,inside)=>{const k=id();return path(outline,W,WL)+`<clipPath id="${k}"><path d="${outline}"/></clipPath><g clip-path="url(#${k})">${inside}</g>`;};
// a leg or arm drawn as one thick stroke, with its paw at the end
export const limb=(d,x,y,r=0,far=false)=>`<path d="${d}" fill="none" stroke="${WL}" stroke-width="66" stroke-linecap="round"/><path d="${d}" fill="none" stroke="${far?'#e4d9ca':W}" stroke-width="57" stroke-linecap="round"/><g transform="translate(${x},${y}) rotate(${r}) scale(.84)">${paw(0,0)}</g>`;
export function arm(side,[ex,ey],[x,y]){ // shoulder, elbow, wrist
 const a=[400+side*80,446],L=[],R=[];
 for(let i=0;i<=12;i++){const t=i/12,u=1-t,px=u*u*a[0]+2*u*t*ex+t*t*x,py=u*u*a[1]+2*u*t*ey+t*t*y,dx=2*u*(ex-a[0])+2*t*(x-ex),dy=2*u*(ey-a[1])+2*t*(y-ey),n=Math.hypot(dx,dy),w=40-14*t;L.push([px-dy/n*w,py+dx/n*w]);R.unshift([px+dy/n*w,py-dx/n*w]);}
 const pts=q=>q.map(c=>c.map(v=>v.toFixed(1)).join(',')).join(' L');
 return `<path d="M${pts(L)} L${pts(R)}" fill="${W}" stroke="${WL}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${a[0]-side*6}" cy="${a[1]}" r="36" fill="${W}"/>`;}
export const palm=(x,y,r=0)=>g(x,y,1,`<g transform="rotate(${r})">`+path('M-34,18 C-44,-2 -40,-20 -30,-24 C-28,-38 -12,-42 -6,-34 C0,-42 16,-42 18,-32 C30,-34 38,-18 34,-6 C40,10 32,28 14,32 C-4,36 -26,34 -34,18Z',G,'#75655b')+`<g fill="#ee9fab"><path d="M0,-2 C12,-2 20,10 14,18 C8,24 -8,24 -14,18 C-20,10 -12,-2 0,-2Z"/><circle cx="-20" cy="-9" r="6"/><circle cx="-5" cy="-20" r="6"/><circle cx="12" cy="-18" r="6"/><circle cx="23" cy="-4" r="5"/></g></g>`);
export const fist=(x,y,r=0)=>g(x,y,1,`<g transform="rotate(${r})">`+path('M-32,-12 C-34,-28 -14,-34 0,-32 C20,-36 36,-26 34,-8 C40,8 34,26 16,28 C2,34 -20,32 -30,20 C-38,10 -36,-2 -32,-12Z',G,'#75655b')+hair(['M-10,-12 h30','M-10,2 h34','M-8,16 h26'],'#75655b',4)+`</g>`);
const flip=t=>`<g transform="translate(800,0) scale(-1,1)">${t}</g>`;
export const cheer=arm(1,[606,486],[656,352])+arm(-1,[194,486],[144,352]);
export const cheerPaws=palm(660,332,14)+palm(140,332,-14);
// both paws round something at his chest: put `mid` under the bandana and `front` over it
export const hug=(item,half=106,y=538)=>({legs:[],mid:arm(1,[540,500],[400+half,y])+arm(-1,[260,500],[400-half,y]),front:item+fist(400-half-2,y+4,12)+fist(400+half+2,y+4,-12)});
// wag: tail angle. legs: the ones on the ground. mid: arms and what they hold, under the bandana. front: paws over his ears. side: -1 puts his tail on the left, 0 hides it
export const sitting=(m,o,wag=0,{legs,mid='',front='',side=1,...face}={})=>(side?side<0?flip(tail(wag)):tail(wag):'')+sit(o,legs)+mid+neck(o)+head(m,o,face)+front;
export function nap(m,o){ // curled up on his side, chin on the floor
 const B='M330,470 C380,384 560,372 650,440 C704,482 716,540 690,588 C660,606 600,604 560,604 L330,600Z',k=id();
 const knit=`<path d="M300,360 L618,360 Q664,480 628,620 L300,620Z" fill="#3fa37c"/>${zig(320,650,[430,478,526,574])}<path d="M618,380 Q664,490 628,620" fill="none" stroke="#2b7a5b" stroke-width="24"/>`;
 return patch(B,`${fur([[588,340],[604,386],[594,406],[600,430],[590,450],[592,476],[568,462],[542,444],[528,442],[506,422],[490,428],[468,426],[466,452],[456,474],[460,502],[454,522],[466,546],[490,550],[512,562],[534,556],[552,540],[572,532],[588,514],[608,506],[618,528],[616,548],[630,572],[640,620],[760,620],[760,340]])}${hair(['M500,460 C492,484 494,508 504,528','M624,416 C650,430 670,452 680,484','M640,462 C656,480 664,504 664,530'],DS)}${o==='sweater'?knit:''}`)+(o==='sweater'?`<path d="${B}" fill="none" stroke="${WL}" stroke-width="5" stroke-linejoin="round"/>`:hair(['M516,404 q22,6 36,26','M572,548 q18,10 22,34'],WS))
 +patch('M690,560 C742,580 742,626 690,640 C640,654 570,650 520,634 C530,628 526,618 516,612 C530,606 534,598 530,588 C580,604 640,600 690,560Z',fur([[760,660],[690,660],[684,640],[668,630],[676,614],[662,602],[668,580],[660,540],[760,540]]))+hair(['M560,616 C594,625 626,625 652,618'],WS)
 +limb('M262,590 L222,626',216,640)
 // his bandana has slid round to the shoulder, where it shows
 +(BANDANAS[o]?`<clipPath id="${k}"><path d="${B}"/></clipPath><g clip-path="url(#${k})"><g transform="translate(432,500) rotate(-78) scale(1.1) translate(-400,-420)">${neck(o)}</g></g>`:'')
 +limb('M424,590 L404,630',402,644)
 +`<g transform="translate(-86,222) scale(.9) rotate(-5 400 260)">${o==='bowtie'?`<g transform="translate(40,26) scale(.9)">${neck(o)}</g>`:''}${head(m,o,{nap:true})}</g>`;}
export function loaf(m,o,face){ // lying down facing you, front paws out
 return `<g transform="translate(34,-2)">${tail(18)}</g>`+patch('M186,610 C170,480 262,410 400,410 C538,410 630,480 614,610 C606,664 194,664 186,610Z',fur([[120,466],[224,470],[244,488],[246,508],[260,526],[252,546],[256,566],[238,582],[240,602],[240,622],[222,680],[120,690]])
  +fur([[680,454],[578,460],[550,482],[556,502],[542,520],[564,534],[578,545],[575,560],[558,568],[556,584],[570,590],[556,610],[590,628],[590,680],[680,680]])+hair(['M212,496 C204,516 202,540 204,562','M596,486 C600,498 602,510 602,520','M598,574 C602,586 602,598 600,612'],DS))
 +hair(['M236,572 q22,24 14,58','M564,572 q-22,24 -14,58'],WS)
 +(o==='sweater'?jumper('M250,446 C330,396 470,396 550,446 C566,520 560,590 548,650 L252,650 C240,590 234,520 250,446Z',210,600,[560,606]):'')
 +path('M560,652 C560,622 604,612 626,634 C640,650 630,668 606,668 C580,670 562,668 560,652Z',G,'#75655b')
 +`<g transform="translate(0,112)"><g transform="translate(${o==='bowtie'?'0,0':'60,60) scale(.85'})">${neck(o)}</g></g>`
 +limb('M246,612 C262,646 296,660 330,662',342,664,4)+limb('M554,612 C538,646 504,660 470,662',458,664,-4)+`<g transform="translate(0,112)">${head(m,o,face)}</g>`;}
const SIDES={ // body and thigh, both drawn facing left
 left:[fur([[574,330],[590,380],[580,398],[586,424],[574,444],[576,470],[552,456],[526,436],[512,434],[490,414],[474,420],[452,418],[450,444],[440,466],[444,494],[438,516],[450,540],[474,544],[496,558],[522,554],[546,564],[572,556],[590,562],[596,538],[610,524],[610,502],[640,496],[690,600],[760,600],[760,330]])+hair(['M482,452 C474,476 476,500 486,518','M604,402 C634,408 656,422 672,446','M588,440 C600,448 608,460 611,474'],DS),
  fur([[612,502],[616,474],[644,456],[672,456],[692,478],[700,506],[722,534],[712,546],[708,562],[690,560],[678,568],[672,548],[656,538],[654,520],[634,508]])+hair(['M664,496 C670,514 678,526 688,536'],DS)],
 right:[fur([[536,330],[532,380],[508,388],[494,404],[472,408],[456,426],[438,432],[436,454],[424,474],[430,498],[422,522],[438,538],[444,556],[468,554],[490,570],[514,560],[538,572],[562,560],[580,564],[582,540],[590,520],[606,500],[640,496],[690,600],[760,600],[760,330]])+hair(['M468,446 C458,472 460,500 470,522','M548,404 C530,436 526,476 534,512','M610,400 C640,410 660,424 676,450'],DS),
  fur([[612,502],[616,474],[644,456],[672,456],[692,478],[700,506],[722,534],[712,546],[708,562],[690,560],[678,568],[672,548],[656,538],[654,520],[634,508]])+hair(['M672,492 C676,510 684,524 694,534'],DS)]};
// gait: how far his legs have swung in from a full stretch, in degrees
export function run(m,o,{gait=0,right=false,...face}={}){ // full gallop to the left, or to the right showing his right side
 const side=SIDES[right?'right':'left'];
 const front=t=>`<g transform="rotate(${-gait} 370 500)">${t}</g>`,hind=t=>`<g transform="rotate(${gait} 650 490)">${t}</g>`;
 const dog=`<g transform="translate(128,-134)">${tail(-2)}</g>`+front(limb('M420,540 C410,580 380,606 340,618',326,624,20,true))+hind(limb('M610,520 C620,574 650,606 700,612',716,614,-22,true))
 +patch('M250,400 C350,362 560,372 650,404 C716,430 722,510 680,550 C620,584 470,590 390,582 C290,572 226,490 250,400Z',side[0])
 +path('M236,300 L396,300 C404,350 420,376 440,392 L262,470 C238,440 232,380 236,300Z',W,'none',0)
 +(o==='sweater'?jumper('M250,400 C340,364 480,360 556,374 Q612,480 560,585 C500,590 450,590 390,584 C290,574 226,490 250,400Z',200,620,[410,460,510])+st('M556,376 Q612,480 560,583','#2b7a5b',22):'')
 +front(limb('M350,520 C330,560 290,574 250,574',234,578,18)+(o==='sweater'?`<path d="M352,512 C338,546 316,562 288,570" fill="none" stroke="#2b7a5b" stroke-width="76"/><path d="M354,508 C340,542 322,554 304,561" fill="none" stroke="#3fa37c" stroke-width="66"/><circle cx="354" cy="506" r="38" fill="#3fa37c"/>${st('M330,508 l14,17 l16,-17 l16,17','#ffd98a',9)}`:''))+hind(limb('M656,500 C676,552 716,570 772,564',788,562,-32)+side[1])
 +`<g transform="translate(${o==='bowtie'?'-96,0':'-24,60) scale(.85'})">${neck(o)}</g><g transform="translate(-96,0)">${head(m,o,{turn:-15,look:[-5,1],...face})}</g>`;
 return right?flip(dog):dog;}

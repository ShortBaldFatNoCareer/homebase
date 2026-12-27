// Redraws every picture of Wilson. Run: npm i sharp && node tools/draw_wilson.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
const out=new URL('../homebase/assets/wilson/', import.meta.url).pathname;
const W='#fbf7ef',WS='#ddd3c5',WL='#b9ab9a', D='#34302f',DS='#6b6260',DL='#1d1a1a', T='#e2d3bf',TS='#b89470',TL='#a08565', G='#b5a89c', K='#171211', P='#f0919d';
const path=(d,f,s,sw=5)=>`<path d="${d}" fill="${f}" stroke="${s}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/>`;
const hair=(arr,c,sw=5,o=1)=>arr.map(d=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${sw}" stroke-linecap="round" opacity="${o}"/>`).join('');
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
function headShape(){
 // tousled crown, tufty cheeks
 return path('M262,232 C262,158 316,110 370,106 C374,96 383,91 391,93 C391,98 394,101 399,101 C403,92 413,87 422,91 C420,97 424,103 430,106 C484,110 538,158 538,232 C536,264 530,292 516,316 C522,324 520,332 514,338 C516,346 510,352 502,354 C500,364 490,368 480,368 C460,386 430,394 400,394 C370,394 340,386 320,368 C310,368 300,364 298,354 C290,352 284,346 286,338 C280,332 278,324 284,316 C270,292 264,264 262,232Z',D,DL)
 +hair(['M290,262 C290,290 298,312 312,330','M510,262 C510,290 502,312 488,330','M366,118 C346,122 326,134 314,150','M434,118 C454,122 474,134 486,150'],DS)
 // white patch: fans over the forehead, narrows between the brows, runs down to the nose
 +path('M400,300 C392,270 390,244 384,220 C374,196 352,184 328,186 C336,178 334,170 340,162 C346,166 348,154 356,146 C362,150 364,136 372,130 C378,138 382,126 392,122 C396,132 402,122 410,122 C414,132 420,128 428,132 C432,142 438,142 444,148 C450,158 456,160 460,166 C464,174 466,180 472,186 C448,184 426,196 416,220 C410,244 408,270 400,300Z',W,WL,4)
 +hair(['M356,168 C372,174 384,190 390,214','M378,146 C386,168 392,190 395,212','M401,138 C400,164 402,186 401,214','M426,146 C416,168 410,190 407,212','M446,170 C430,176 418,192 411,214'],WS,4);
}
function muzzle(){ // tan, scruffy
 return path('M400,284 C356,282 318,306 306,342 C300,362 306,376 300,392 C312,388 316,396 322,410 C332,400 340,408 350,424 C360,412 370,418 382,432 C390,420 410,420 418,432 C430,418 440,412 450,424 C460,408 468,400 478,410 C484,396 488,388 500,392 C494,376 500,362 494,342 C482,306 444,282 400,284Z',T,TL,4)
 +path('M400,262 C392,276 372,290 364,306 C380,300 420,300 436,306 C428,290 408,276 400,262Z',W,'none',0)
 +hair(['M340,328 C328,344 324,362 326,378','M362,340 C352,358 350,376 354,392','M460,328 C472,344 476,362 474,378','M438,340 C448,358 450,376 446,392','M318,352 C312,368 314,380 312,386','M482,352 C488,368 486,380 488,386'],TS,6,.8);
}
function eyes(m){ const y=248;
 const brow=hair(['M314,210 q22,-18 46,-6','M486,210 q-22,-18 -46,-6'],TS,8,.85);
 if(m==='sleepy') return brow+hair([`M316,${y} q24,22 50,2`,`M434,${y+2} q26,20 50,-2`],'#f3e7da',8);
 if(m==='zoomies') return brow+hair([`M314,${y+12} q26,-34 54,2`,`M432,${y+14} q28,-36 54,-2`],'#f3e7da',9);
 return brow+[342,458].map(x=>`<ellipse cx="${x}" cy="${y}" rx="29" ry="30" fill="#f6efe6"/><circle cx="${x}" cy="${y+1}" r="25" fill="#5a3824"/><circle cx="${x}" cy="${y+1}" r="17" fill="${K}"/><circle cx="${x+9}" cy="${y-9}" r="8.5" fill="#fff"/><circle cx="${x-8}" cy="${y+11}" r="4" fill="#fff" opacity=".8"/>`).join('');}
function nose(m){
 const n=`<path d="M366,302 q34,-20 68,0 q4,26 -34,40 q-38,-14 -34,-40Z" fill="${K}"/><ellipse cx="386" cy="306" rx="10" ry="5" fill="#fff" opacity=".5"/>`;
 if(m==='happy'||m==='zoomies'){const t=m==='zoomies'?46:32;return `<path d="M360,352 q20,14 40,-2 q20,16 40,2 q0,50 -40,52 q-40,-2 -40,-52Z" fill="#5f2129"/><path d="M379,374 q21,-14 42,0 v${t} q-21,24 -42,0Z" fill="${P}"/><path d="M400,374 v${t-6}" stroke="#cf6a78" stroke-width="4" stroke-linecap="round"/>`+hair(['M360,352 q20,14 40,-2 q20,16 40,2','M400,338 v12'],K,6)+n;}
 return hair(['M400,338 v14','M364,354 q18,16 36,-2 q18,18 36,2'],K,6)+n;}
function shades(o){return o!=='shades'?'':`<g fill="#8a2be2" stroke="#e9d9ff" stroke-width="6" stroke-linejoin="round"><path d="M296,220 h94 q4,62 -44,64 q-50,-2 -50,-64Z M410,220 h94 q0,62 -50,64 q-48,-2 -44,-64Z"/><path d="M388,230 h24" stroke-width="10"/><path d="M312,232 h26 l-20,28Z M426,232 h26 l-20,28Z" fill="#fff" opacity=".35" stroke="none"/></g>`;}
function hat(o){
 if(o==='party') return `<g transform="translate(400,124)"><path d="M-58,6 L0,-112 L58,6 Q0,28 -58,6Z" fill="#ffc94d" stroke="#d99b1c" stroke-width="5" stroke-linejoin="round"/><path d="M-41,-30 L31,-50 M-52,0 L48,-16" stroke="#ef6f8e" stroke-width="11" stroke-linecap="round"/><circle cy="-114" r="17" fill="#ef6f8e"/></g>`;
 if(o==='crown') return `<g transform="translate(400,128)"><path d="M-74,8 L-84,-68 L-39,-30 L0,-86 L39,-30 L84,-68 L74,8 Q0,30 -74,8Z" fill="#ffd15c" stroke="#c98d12" stroke-width="6" stroke-linejoin="round"/><circle cx="-84" cy="-72" r="9" fill="#ef6f8e"/><circle cy="-90" r="10" fill="#5b8def"/><circle cx="84" cy="-72" r="9" fill="#ef6f8e"/><circle cy="-10" r="11" fill="#e2445c"/></g>`; return '';}
function head(m,o){const l={sleepy:0,content:0,happy:3,zoomies:20}[m];return headShape()+muzzle()+eyes(m)+nose(m)+ear(-1,l)+ear(1,l)+shades(o)+hat(o);}
function web(cx,cy,r){const n=7,a=k=>Math.PI*(k/(n-1));let d='';for(let k=0;k<n;k++)d+=`M${cx},${cy} l${r*Math.cos(a(k))},${r*Math.sin(a(k))} `;
 for(const f of [.35,.65,.95])for(let k=0;k<n-1;k++){const p=j=>[cx+r*f*Math.cos(a(j)),cy+r*f*Math.sin(a(j))],q=[cx+r*f*.82*Math.cos(a(k+.5)),cy+r*f*.82*Math.sin(a(k+.5))];d+=`M${p(k)} Q${q} ${p(k+1)} `;}
 return `<path d="${d}" fill="none" stroke="#f1e6fb" stroke-width="3.5" stroke-linecap="round"/>`;}
let uid=0;
const ghost=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><path d="M-15,18 V-4 a15,17 0 0 1 30,0 V18 l-7,-6 -8,6 -8,-6Z" fill="#fff"/><circle cx="-5" cy="-3" r="2.6" fill="#222"/><circle cx="6" cy="-3" r="2.6" fill="#222"/></g>`;
const pumpkin=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><ellipse rx="17" ry="13" fill="#f0772b"/><ellipse rx="8" ry="13" fill="#ff9447"/><path d="M-2,-12 q0,-8 6,-9" stroke="#5d9b45" stroke-width="5" fill="none" stroke-linecap="round"/></g>`;
// ---- his bandanas: [cloth, edge, motifs scattered over it, extra drawing under the motifs]
const g=(x,y,k,t)=>`<g transform="translate(${x},${y}) scale(${k})">${t}</g>`, st=(d,c,w=4)=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`, pf=(d,c)=>`<path d="${d}" fill="${c}"/>`;
const flake=(x,y,k)=>g(x,y,k,[0,60,120].map(a=>`<g transform="rotate(${a})">${st('M0,-17 V17 M-5,-13 L0,-8 L5,-13 M-5,13 L0,8 L5,13','#fff',3.5)}</g>`).join(''));
const tree=(x,y,k)=>g(x,y,k,pf('M0,-20 L10,-6 H5 L14,6 H7 L17,17 H-17 L-7,6 H-14 L-5,-6 H-10Z','#2f8f4e')+'<rect x="-3" y="17" width="6" height="6" fill="#7a4a2b"/><circle cy="-20" r="4" fill="#ffd34d"/><circle cx="-4" cy="4" r="2.5" fill="#fff"/><circle cx="6" cy="11" r="2.5" fill="#fff"/>');
const cane=(x,y,k)=>g(x,y,k,st('M-6,18 V-6 a8,8 0 0 1 16,0','#fff',8)+`<path d="M-6,18 V-6 a8,8 0 0 1 16,0" fill="none" stroke="#e2445c" stroke-width="8" stroke-dasharray="5 6"/>`);
const star=(c)=>(x,y,k)=>g(x,y,k,pf('M0,-17 L5,-5 L17,-5 L8,3 L11,16 L0,8 L-11,16 L-8,3 L-17,-5 L-5,-5Z',c));
const heart=(c)=>(x,y,k)=>g(x,y,k,pf('M0,17 C-30,-5 -16,-26 0,-10 C16,-26 30,-5 0,17Z',c));
const clover=(x,y,k)=>g(x,y,k,[0,120,240].map(a=>`<g transform="rotate(${a})">${pf('M0,0 C-16,-8 -10,-22 0,-15 C10,-22 16,-8 0,0Z','#7ed08a')}</g>`).join('')+st('M0,2 q2,10 7,15','#7ed08a',3.5));
const flower=(c)=>(x,y,k)=>g(x,y,k,[0,72,144,216,288].map(a=>`<ellipse cy="-10" rx="7" ry="9" fill="${c}" transform="rotate(${a})"/>`).join('')+'<circle r="6" fill="#ffd34d"/>');
const egg=(c,d)=>(x,y,k)=>g(x,y,k,pf('M0,-18 C11,-18 16,-1 16,5 A16,14 0 0 1 -16,5 C-16,-1 -11,-18 0,-18Z',c)+st('M-14,1 l5,-5 5,5 5,-5 5,5 5,-5 3,4',d,3.5));
const melon=(x,y,k)=>g(x,y,k,pf('M-20,-8 H20 A20,20 0 0 1 -20,-8Z','#3f9d57')+pf('M-15,-8 H15 A15,15 0 0 1 -15,-8Z','#ff5d6c')+'<g fill="#3a1a1c"><circle cx="-6" cy="-3" r="1.8"/><circle cx="6" cy="-3" r="1.8"/><circle cy="2" r="1.8"/></g>');
const sun=(x,y,k)=>g(x,y,k,[0,45,90,135].map(a=>`<g transform="rotate(${a})">${st('M0,-18 V-13 M0,18 V13','#ffd34d',4)}</g>`).join('')+'<circle r="9.5" fill="#ffd34d"/>');
const leaf=(c)=>(x,y,k)=>g(x,y,k,pf('M0,-19 L5,-9 L12,-13 L10,-3 L18,0 L9,6 L11,12 L0,10 L-11,12 L-9,6 L-18,0 L-10,-3 L-12,-13 L-5,-9Z',c)+st('M0,8 V20','#8a4b22',3.5));
const acorn=(x,y,k)=>g(x,y,k,pf('M-10,-2 H10 C10,10 4,14 0,18 C-4,14 -10,10 -10,-2Z','#d99a55')+pf('M-13,-2 C-13,-14 13,-14 13,-2Z','#8a5230')+st('M0,-11 V-17','#8a5230',3.5));
const burst=(c)=>(x,y,k)=>g(x,y,k,[0,30,60,90,120,150].map(a=>`<g transform="rotate(${a})">${st('M0,-17 V-7 M0,17 V7',c,3.5)}</g>`).join(''));
const SPOTS=[[318,428,.8],[486,426,.8],[354,464,1],[448,460,.95],[401,492,1.05],[402,535,.7]], DOTS=[[336,446],[466,446],[376,508],[430,506],[384,470],[420,468]];
const scatter=(ms,dot)=>DOTS.map(([x,y])=>`<circle cx="${x}" cy="${y}" r="3.2" fill="${dot}"/>`).join('')+SPOTS.map(([x,y,k],i)=>ms[i%ms.length](x,y,k)).join('');
const stripes=Array.from({length:7},(_,i)=>`<path d="M280,${440+i*20} H520" stroke="#fff" stroke-width="9"/>`).join('');
const BANDANAS={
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
function neck(o){
 if(BANDANAS[o]){const [cloth,rim,art]=BANDANAS[o],c='bd'+(uid++),d='M282,396 Q400,446 518,396 L506,430 Q456,480 402,560 Q344,480 294,430Z';return `<clipPath id="${c}"><path d="${d}"/></clipPath>`+path(d,cloth,rim)+`<g clip-path="url(#${c})">${art()}</g><circle cx="400" cy="440" r="15" fill="#d9dde3" stroke="#8d949e" stroke-width="4"/>`;}
 if(o==='bowtie') return `<path d="M394,446 C346,404 312,418 314,452 C312,484 346,494 394,462Z M406,446 C454,404 488,418 486,452 C488,484 454,494 406,462Z" fill="#e2445c" stroke="#9c2438" stroke-width="5" stroke-linejoin="round"/><rect x="384" y="436" width="32" height="36" rx="10" fill="#9c2438"/>`; return '';}
const zig=(x0,x1,ys)=>ys.map((y,i)=>{let d=`M${x0},${y}`;for(let x=x0+18,k=0;x<=x1;x+=18,k++)d+=` L${x},${y+(k%2?0:17)}`;return `<path d="${d}" fill="none" stroke="${i%2?'#ffd98a':'#fff'}" stroke-width="9" stroke-linejoin="round"/>`;}).join('');
const paw=(x,y)=>path(`M${x-42},${y+20} C${x-52},${y-8} ${x-34},${y-30} ${x-2},${y-30} C${x+34},${y-30} ${x+50},${y-6} ${x+42},${y+20} C${x+30},${y+30} ${x+22},${y+24} ${x+14},${y+30} C${x+4},${y+26} ${x-6},${y+26} ${x-14},${y+30} C${x-24},${y+24} ${x-34},${y+30} ${x-42},${y+20}Z`,G,'#75655b')+hair([`M${x-14},${y+2} v16`,`M${x+12},${y+2} v16`],'#75655b',4);
const tail=r=>`<g transform="translate(540,560) rotate(${r})">`+path('M-14,26 C36,30 62,-6 58,-64 C56,-104 84,-132 116,-126 C112,-112 124,-106 138,-104 C130,-92 140,-80 152,-72 C142,-60 146,-44 150,-32 C136,-26 134,-8 130,8 C116,8 108,24 98,36 C84,34 74,46 60,54 C36,58 0,56 -14,26Z',W,WL)+hair(['M84,-90 C92,-40 82,6 48,34','M112,-88 C120,-44 110,-6 86,20'],WS)+`</g>`;
const TORSO='M318,372 C276,412 262,452 268,486 C254,498 258,520 248,540 C256,556 246,574 252,592 C262,622 300,640 400,642 C500,640 540,622 550,590 C556,572 546,556 552,538 C544,520 546,500 532,486 C538,452 524,412 482,372Z';
function sit(o){let c='t'+(uid++);
 let g=path(TORSO,W,WL)+`<clipPath id="${c}"><path d="${TORSO}"/></clipPath><g clip-path="url(#${c})"><path d="M516,420 C486,450 478,500 490,540 C500,580 496,610 520,650 L600,650 L600,420Z" fill="${D}"/><path d="M286,430 C300,462 292,500 270,520 L230,520 L230,430Z" fill="${D}"/>`+hair(['M528,470 C514,500 516,540 526,574'],DS)+`</g>`
 +hair(['M356,470 q-14,16 -4,34 q8,14 -4,30','M400,500 q-14,16 -4,34 q8,14 -4,30','M444,470 q-14,16 -4,34 q8,14 -4,30'],WS);
 if(o==='sweater'){const d='M318,372 C274,414 256,470 250,556 Q400,606 550,556 C544,470 526,414 482,372Z',k='s'+(uid++);g+=`<clipPath id="${k}"><path d="${d}"/></clipPath>`+path(d,'#3fa37c','#2b7a5b',6)+`<g clip-path="url(#${k})">${zig(236,560,[450,498])}<path d="M244,566 Q400,616 556,566" fill="none" stroke="#2b7a5b" stroke-width="24"/></g>`;}
 // front legs
 const leg=x=>path(`M${x-34},560 C${x-42},590 ${x-34},610 ${x-38},640 L${x+38},640 C${x+34},610 ${x+42},590 ${x+34},560 C${x+16},548 ${x-16},548 ${x-34},560Z`,W,'none',0)+hair([`M${x-34},572 C${x-40},596 ${x-34},612 ${x-37},638`,`M${x+34},572 C${x+40},596 ${x+34},612 ${x+37},638`],WL);
 return g+leg(344)+leg(456)+paw(342,662)+paw(458,662);}
const ball=(x,y,r=34)=>`<g transform="translate(${x},${y})"><circle r="${r}" fill="#d6ea3a" stroke="#a3b81e" stroke-width="5"/><path d="M${-r*.75},${-r*.6} Q0,0 ${-r*.6},${r*.75} M${r*.75},${-r*.6} Q${r*.1},0 ${r*.6},${r*.75}" fill="none" stroke="#fff" stroke-width="5"/></g>`;
const BG={sleepy:['#4b5a9a','#7381bd'],content:['#7fc4b8','#a8ddcf'],happy:['#ffb765','#ffd89a'],zoomies:['#ff8b98','#ffbdb0']};
function scene(m,o){const [a,b]=BG[m];let s='';
 if(m==='sleepy'){
  s=`<g fill="#fff">${[[90,90,4],[190,170,3],[470,60,4],[720,220,3],[560,140,3],[60,300,3]].map(([x,y,r])=>`<circle cx="${x}" cy="${y}" r="${r}" opacity=".85"/>`).join('')}</g><path d="M690,66 a52,52 0 1 0 34,86 a44,44 0 1 1 -34,-86Z" fill="#ffe9a8"/>`
  +`<ellipse cx="410" cy="614" rx="350" ry="82" fill="#5c8f7d"/><ellipse cx="410" cy="590" rx="318" ry="62" fill="#a9d3bf"/>`;
  const B='M330,470 C380,384 560,372 650,440 C704,482 716,540 690,588 C660,606 600,604 560,604 L330,600Z',c='z'+(uid++);
  s+=path(B,W,WL)+`<clipPath id="${c}"><path d="${B}"/></clipPath><g clip-path="url(#${c})"><path d="M440,380 C452,440 520,470 580,470 C640,474 660,520 640,560 C680,560 740,540 740,440 L640,360Z" fill="${D}"/>${hair(['M520,414 C560,424 610,436 646,470','M560,404 C610,414 660,440 684,486'],DS)}</g>`+hair(['M500,500 q30,10 40,34','M560,512 q28,12 34,36'],WS);
  if(o==='sweater'){const k='y'+(uid++),d='M430,410 C490,384 570,386 622,420 C650,480 650,544 634,602 L430,602Z';s+=`<clipPath id="${k}"><path d="${d}"/></clipPath>`+path(d,'#3fa37c','#2b7a5b',6)+`<g clip-path="url(#${k})">${zig(410,660,[448,496,544])}</g>`;}
  s+=path('M690,560 C742,580 742,626 690,640 C640,654 570,650 520,634 C530,628 526,618 516,612 C530,606 534,598 530,588 C580,604 640,600 690,560Z',W,WL)+hair(['M560,616 C610,628 660,622 694,602'],WS);
  s+=`<g transform="translate(-86,222) scale(.9) rotate(-5 400 260)">${BANDANAS[o]||o==='bowtie'?`<g transform="translate(${o==='bowtie'?'40,26':'40,0'}) scale(.9)">${neck(o)}</g>`:''}${head(m,o)}</g>`+`<g transform="translate(-60,-24)">${paw(276,664)}${paw(462,668)}</g>`
  +`<g fill="#fff" font-family="DejaVu Sans" font-weight="700"><text x="500" y="318" font-size="44">z</text><text x="540" y="274" font-size="58" opacity=".9">z</text><text x="590" y="218" font-size="72" opacity=".8">z</text></g>`;
 } else {
  const hill={content:'#5fab96',happy:'#8cc36c',zoomies:'#f2607a'}[m];
  if(m==='happy') s+=`<circle cx="690" cy="104" r="58" fill="#fff3c4"/>`;
  if(m==='zoomies') s+=`<g stroke="#fff" stroke-width="10" stroke-linecap="round" opacity=".9"><path d="M36,330 h84 M22,400 h110 M50,470 h74 M690,330 h84 M676,400 h104 M690,470 h70"/></g>`;
  s+=`<path d="M0,610 Q220,565 420,602 T800,590 V720 H0Z" fill="${hill}"/><ellipse cx="400" cy="${m==='zoomies'?690:684}" rx="${m==='zoomies'?165:220}" ry="22" fill="#000" opacity=".15"/>`;
  const dog=tail({content:8,happy:-6,zoomies:-20}[m])+sit(o)+neck(o)+head(m,o);
  s+=m==='zoomies'?`<g transform="translate(56,40) scale(.86) rotate(-5 400 400)">${dog}</g>`:`<g transform="translate(48,72) scale(.88)">${dog}</g>`;
  if(m==='happy') s+=ball(142,640,36)+`<g fill="#ef6f8e">${[[120,180,1],[176,110,.65],[700,300,.8]].map(([x,y,k])=>`<path transform="translate(${x},${y}) scale(${k})" d="M0,26 C-46,-8 -24,-40 0,-16 C24,-40 46,-8 0,26Z"/>`).join('')}</g>`;
  if(m==='content') s+=ball(664,656,32);
  if(m==='zoomies') s+=ball(664,196,36)+`<g fill="#fff3c4">${[[110,150],[96,580],[716,570]].map(([x,y])=>`<path transform="translate(${x},${y})" d="M0,-24 L7,-7 L24,0 L7,7 L0,24 L-7,7 L-24,0 L-7,-7Z"/>`).join('')}</g><path d="M700,230 q30,30 26,70" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-dasharray="4 16"/>`;
 }
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 720" width="800" height="720"><defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="800" height="720" fill="url(#g)"/>${s}</svg>`;}
const moods=['sleepy','content','happy','zoomies'],fits=['plain',...Object.keys(BANDANAS),'bowtie','sweater','party','shades','crown'];
for(const m of moods)for(const f of fits){const b=await sharp(Buffer.from(scene(m,f))).png({palette:true,quality:100,effort:10}).toBuffer();fs.writeFileSync(`${out}${m}_${f}.png`,b);}
await sharp(Buffer.from(scene('happy','bandana')),{density:144}).extract({left:220,top:120,width:1160,height:1160}).resize(1024).png({palette:true}).toFile(new URL('../docs/wilson_avatar.png', import.meta.url).pathname);

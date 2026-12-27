// Redraws every picture of Wilson. Run: npm i sharp && node tools/draw_wilson.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
const out=new URL('../homebase/assets/wilson/', import.meta.url).pathname;
const W='#fbf7ef',WS='#ddd3c5',WL='#b9ab9a', D='#34302f',DS='#6b6260',DL='#1d1a1a', T='#e2d3bf',TS='#b89470',TL='#a08565', G='#b5a89c', K='#171211', P='#f0919d';
const path=(d,f,s,sw=5)=>`<path d="${d}" fill="${f}" stroke="${s}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/>`;
const hair=(arr,c,sw=5,o=1)=>arr.map(d=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${sw}" stroke-linecap="round" opacity="${o}"/>`).join('');
// ear: long, dark, wavy
function ear(s,lift){return `<g transform="translate(${400+s*104},206) scale(${s*1.02},.86) rotate(${-lift})">`
 +path('M-30,-8 C-28,-34 0,-46 22,-42 C62,-36 84,0 92,44 C104,84 92,112 102,146 C108,176 90,196 84,222 C76,212 70,214 64,232 C54,218 48,220 38,236 C32,220 24,218 12,226 C8,200 -8,186 -4,152 C0,120 -16,90 -22,54 C-28,30 -32,12 -30,-8Z',D,DL)
 +hair(['M16,-14 C48,20 46,56 54,90 C60,120 50,150 56,186','M-6,10 C18,50 14,84 22,120 C28,150 20,172 24,196','M46,-10 C74,26 70,62 78,96 C84,128 74,156 78,184'],DS)+`</g>`;}
function headShape(){
 return path('M400,104 C322,100 268,150 262,232 C258,286 276,336 316,362 C340,384 370,392 400,392 C430,392 460,384 484,362 C524,336 542,286 538,232 C532,150 478,100 400,104Z',D,DL)
 +hair(['M340,128 C306,152 288,186 284,226','M460,128 C494,152 512,186 516,226','M286,262 C286,292 296,316 312,334','M514,262 C514,292 504,316 488,334'],DS)
 // white blaze with ruffled tuft on top
 +path('M400,300 C390,268 388,240 380,214 C366,186 336,178 306,182 C318,170 316,160 326,150 C334,154 336,134 350,126 C356,130 358,106 374,96 C378,104 386,86 398,84 C404,96 414,82 428,92 C430,102 442,102 450,120 C458,118 464,136 476,146 C480,154 484,166 496,178 C466,176 436,186 420,214 C412,240 410,268 400,300Z',W,WL,4)
 +hair(['M340,152 C362,160 380,180 390,210','M374,116 C382,146 390,176 395,208','M401,102 C400,140 402,170 401,214','M430,112 C420,146 412,176 407,208','M464,150 C440,160 422,180 411,210'],WS,4);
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
function head(m,o){const l={sleepy:0,content:0,happy:10,zoomies:42}[m];return headShape()+muzzle()+eyes(m)+nose(m)+ear(-1,l)+ear(1,l)+shades(o)+hat(o);}
function web(cx,cy,r){const n=7,a=k=>Math.PI*(k/(n-1));let d='';for(let k=0;k<n;k++)d+=`M${cx},${cy} l${r*Math.cos(a(k))},${r*Math.sin(a(k))} `;
 for(const f of [.35,.65,.95])for(let k=0;k<n-1;k++){const p=j=>[cx+r*f*Math.cos(a(j)),cy+r*f*Math.sin(a(j))],q=[cx+r*f*.82*Math.cos(a(k+.5)),cy+r*f*.82*Math.sin(a(k+.5))];d+=`M${p(k)} Q${q} ${p(k+1)} `;}
 return `<path d="${d}" fill="none" stroke="#f1e6fb" stroke-width="3.5" stroke-linecap="round"/>`;}
let uid=0;
const ghost=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><path d="M-15,18 V-4 a15,17 0 0 1 30,0 V18 l-7,-6 -8,6 -8,-6Z" fill="#fff"/><circle cx="-5" cy="-3" r="2.6" fill="#222"/><circle cx="6" cy="-3" r="2.6" fill="#222"/></g>`;
const pumpkin=(x,y,k=1)=>`<g transform="translate(${x},${y}) scale(${k})"><ellipse rx="17" ry="13" fill="#f0772b"/><ellipse rx="8" ry="13" fill="#ff9447"/><path d="M-2,-12 q0,-8 6,-9" stroke="#5d9b45" stroke-width="5" fill="none" stroke-linecap="round"/></g>`;
const spooky=ghost(400,490)+pumpkin(352,462)+pumpkin(450,456,.9)+ghost(318,428,.8)+ghost(486,426,.8)+pumpkin(402,535,.7)+`<g fill="#ffcf4a"><circle cx="376" cy="502" r="4"/><circle cx="430" cy="492" r="4"/><circle cx="336" cy="440" r="3"/><circle cx="470" cy="470" r="3"/></g>`;
function neck(o){
 if(o==='bandana'||o==='halloween'){const c='bd'+(uid++),d='M282,396 Q400,446 518,396 L506,430 Q456,480 402,560 Q344,480 294,430Z';return `<clipPath id="${c}"><path d="${d}"/></clipPath>`+path(d,o==='bandana'?'#5b2a7c':'#2b2350',o==='bandana'?'#3a1752':'#17122f')+`<g clip-path="url(#${c})">${o==='bandana'?web(402,424,118):spooky}</g><circle cx="400" cy="440" r="15" fill="#d9dde3" stroke="#8d949e" stroke-width="4"/>`;}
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
  s+=`<g transform="translate(-86,222) scale(.9) rotate(-5 400 260)">${o==='bandana'||o==='halloween'||o==='bowtie'?`<g transform="translate(60,24) scale(.84)">${neck(o)}</g>`:''}${head(m,o)}</g>`+`<g transform="translate(-60,-24)">${paw(300,668)}${paw(424,672)}</g>`
  +`<g fill="#fff" font-family="DejaVu Sans" font-weight="700"><text x="500" y="318" font-size="44">z</text><text x="540" y="274" font-size="58" opacity=".9">z</text><text x="590" y="218" font-size="72" opacity=".8">z</text></g>`;
 } else {
  const hill={content:'#5fab96',happy:'#8cc36c',zoomies:'#f2607a'}[m];
  if(m==='happy') s+=`<circle cx="690" cy="104" r="58" fill="#fff3c4"/>`;
  if(m==='zoomies') s+=`<g stroke="#fff" stroke-width="10" stroke-linecap="round" opacity=".9"><path d="M36,330 h84 M22,400 h110 M50,470 h74 M690,330 h84 M676,400 h104 M690,470 h70"/></g>`;
  s+=`<path d="M0,610 Q220,565 420,602 T800,590 V720 H0Z" fill="${hill}"/><ellipse cx="400" cy="${m==='zoomies'?690:684}" rx="${m==='zoomies'?165:220}" ry="22" fill="#000" opacity=".15"/>`;
  const dog=tail({content:8,happy:-6,zoomies:-20}[m])+sit(o)+(o==='bandana'||o==='halloween'||o==='bowtie'?neck(o):'')+head(m,o);
  s+=m==='zoomies'?`<g transform="translate(56,40) scale(.86) rotate(-5 400 400)">${dog}</g>`:`<g transform="translate(48,72) scale(.88)">${dog}</g>`;
  if(m==='happy') s+=ball(142,640,36)+`<g fill="#ef6f8e">${[[120,180,1],[176,110,.65],[700,300,.8]].map(([x,y,k])=>`<path transform="translate(${x},${y}) scale(${k})" d="M0,26 C-46,-8 -24,-40 0,-16 C24,-40 46,-8 0,26Z"/>`).join('')}</g>`;
  if(m==='content') s+=ball(664,656,32);
  if(m==='zoomies') s+=ball(664,196,36)+`<g fill="#fff3c4">${[[110,150],[96,580],[716,570]].map(([x,y])=>`<path transform="translate(${x},${y})" d="M0,-24 L7,-7 L24,0 L7,7 L0,24 L-7,7 L-24,0 L-7,-7Z"/>`).join('')}</g><path d="M700,230 q30,30 26,70" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-dasharray="4 16"/>`;
 }
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 720" width="800" height="720"><defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="800" height="720" fill="url(#g)"/>${s}</svg>`;}
const moods=['sleepy','content','happy','zoomies'],fits=['plain','bandana','halloween','bowtie','sweater','party','shades','crown'];
for(const m of moods)for(const f of fits){const b=await sharp(Buffer.from(scene(m,f))).png({palette:true,quality:90}).toBuffer();fs.writeFileSync(`${out}${m}_${f}.png`,b);}
await sharp(Buffer.from(scene('happy','bandana')),{density:144}).extract({left:220,top:120,width:1160,height:1160}).resize(1024).png({palette:true}).toFile(new URL('../docs/wilson_avatar.png', import.meta.url).pathname);

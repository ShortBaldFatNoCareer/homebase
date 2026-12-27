// Redraws his short looping animations. Run: npm i sharp && node tools/draw_animated.mjs
// Each is a 320x320 GIF under 512 KB, so it works as a picture in a post and as a sticker.
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {cheer,cheerPaws,head,heart,loaf,nap,neck,path,run,sit,st,tail} from './wilson.mjs';
import {at,cut,zs} from './props.mjs';
const out=new URL('../homebase/assets/animated/', import.meta.url).pathname; fs.mkdirSync(out,{recursive:true});
const N=16, wave=(t,n=1,p=0)=>Math.sin((t*n+p)*2*Math.PI), rot=(a,x,y,t)=>`<g transform="rotate(${a} ${x} ${y})">${t}</g>`;
const squash=(k,y,t)=>`<g transform="translate(0,${y}) scale(1,${k}) translate(0,${-y})">${t}</g>`;
const rise=(t,p)=>(t+p)%1, puff=u=>Math.min(1,u*5,(1-u)*4); // 0 to 1 over the loop, growing in and shrinking out
const CONFETTI=[[90,0,'#ff8fb0'],[170,.45,'#ffd34d'],[250,.8,'#7fd0a0'],[330,.2,'#6fa8ff'],[470,.6,'#ff8fb0'],[560,.1,'#ffd34d'],[640,.7,'#7a5fe0'],[720,.35,'#7fd0a0']];
const mitten=path('M-66,16 C-76,-40 -40,-76 6,-74 L44,-112 L108,-62 L78,-18 C84,14 70,40 40,34 C20,44 -8,42 -24,34 C-44,40 -62,34 -66,16Z','#5bb0a8','#2f7a74',6)+st('M-30,2 V26 M4,0 V32 M38,-4 V26','#2f7a74',5)+path('M36,-126 L66,-158 Q74,-164 82,-158 L138,-112 Q144,-104 138,-96 L112,-62 Q104,-56 96,-62 L38,-108 Q30,-116 36,-126Z','#f4e6c8','#bda679',6)+path('M70,-34 C104,-34 112,2 88,14 C74,20 62,8 64,-8Z','#5bb0a8','#2f7a74',6);
// t runs from 0 to 1 and every movement ends where it began, so the loop has no jump
const MOVES={
 wag:[60,t=>rot(-4+24*wave(t,2),540,580,tail(0))+sit('paws')+rot(-3*wave(t),400,430,neck('paws')+head('happy','paws',{look:[4*wave(t),0]}))],
 celebrate:[60,t=>{const up=Math.abs(wave(t)),y=-64*up; // two hops
  return CONFETTI.map(([x,p,c])=>{const u=rise(t,p);return `<g transform="translate(${x+20*wave(u)},${-60+840*u}) rotate(${360*u}) scale(${Math.max(.45,puff(u))})"><rect x="-23" y="-13" width="46" height="26" rx="6" fill="${c}"/></g>`;}).join('')
   +`<g transform="translate(0,${y})">`+squash(1-.05*(1-up)**2,690,rot(-8+16*wave(t,2),540,580,tail(0))+sit('paws',[])+cheer+neck('paws')+head('stars','paws')+cheerPaws)+'</g>';}],
 nap:[90,t=>at(0,-70,1,squash(1+.022*wave(t),690,nap('sleepy','paws'))+[0,.5].map(p=>{const u=rise(t,p);return zs(500+130*u,400-260*u,(1.1+1.1*u)*puff(u),1);}).join(''))],
 zoomies:[45,t=>{const y=Math.abs(wave(t));return [[600,250,0],[660,330,.4],[640,610,.7]].map(([x,yy,p])=>{const u=rise(t*2,p);return `<path d="M${x+60*u},${yy} h${60*puff(u)}" stroke="#a99bf0" stroke-width="15" stroke-linecap="round"/>`;}).join('')
   +at(8,100-46*y,.86,rot(5*wave(t,1,.1),420,480,run('zoomies','paws',{gait:45*(1-y)})));}],
 pet:[65,t=>{const s=wave(t);return `<g>${rot(1.5*s,400,650,squash(1-.012*(1+s),690,loaf('love','paws')))}</g>`
   +[[130,0],[690,.35],[190,.55],[640,.85]].map(([x,p])=>{const u=rise(t,p);return heart('#ef5f86')(x+16*wave(u),330-260*u,2.6*puff(u));}).join('')
   +at(400+46*s,204+8*Math.cos(4*Math.PI*t),1.1,mitten);}],
};
for(const [name,[delay,draw]] of Object.entries(MOVES)){
 const frames=await Promise.all(Array.from({length:N},(_,i)=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="20 -30 760 760" width="640" height="640">${cut(draw(i/N),14)}</svg>`)).resize(320).png().toBuffer()));
 await sharp(frames,{join:{animated:true}}).gif({delay:Array(N).fill(delay),loop:0,colours:128,dither:0}).toFile(`${out}${name}.gif`);
}

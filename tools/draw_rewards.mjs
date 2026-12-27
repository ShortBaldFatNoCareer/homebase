// Redraws the reward pictures and the level medals. Run: npm i sharp && node tools/draw_rewards.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {path,print,st} from './wilson.mjs';
import {box,fade,oval,spark,thing} from './props.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const save=(svg,file)=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-128 -128 256 256" width="256" height="256">${svg}</svg>`)).png({palette:true,effort:10}).toFile(file);
// reward: [what's on it, tile from, tile to]
const REWARDS={movie:['popcorn','#7a6bd0','#5546ad'],breakfast:['pancakes','#8fd6f5','#5fb0e0'],datenight:['rose','#ffd0dd','#ffa9c2'],nap:['pillow','#5f6fc4','#3b478f'],bath:['bath','#a9e3ea','#6fc3d3'],gaming:['gamepad','#ffe08a','#ffc24d'],
 takeout:['takeout','#ffc79a','#ff9f6b'],nodishes:['dishes','#ffd6e2','#f7a9c0'],toy:['toy','#8fd9c0','#55b596'],trip:['plane','#7fd3ee','#3fa8d6'],surprise:['surprise','#ffd76b','#ffb63d'],coffee:['mug','#d9efc4','#a5d389']};
const tile=([what,a,b])=>fade(a,b,f=>box(-112,-112,224,224,f,'#fff',52,10))+st('M-84,-52 Q-82,-84 -50,-86','#fff',8).replace('/>',' opacity=".6"/>')+thing(what,0,4,1.08)+spark(74,-70,.7,'#fff')+spark(-76,72,.5,'#fff');
// his collar tag: a new shape and metal for each rank, so they differ even when tiny
const TAGS=[ // [shape, metal, line, middle, paw size and height]
 ['M0,-70 A82,82 0 1 1 -.1,-70Z','#d99a63','#8a5a38','#f3c79a',2.9,6],
 ['M-60,-26 C-66,-66 -112,-50 -106,-14 C-124,4 -104,50 -72,40 C-66,48 -60,54 -50,54 H50 C60,54 66,48 72,40 C104,50 124,4 106,-14 C112,-50 66,-66 60,-26 C54,-34 46,-38 36,-38 H-36 C-46,-38 -54,-34 -60,-26Z','#cdd6e4','#66738a','#f4f7fb',2.3,-2],
 ['M0,100 C-140,16 -112,-84 -44,-70 C-20,-66 -6,-52 0,-38 C6,-52 20,-66 44,-70 C112,-84 140,16 0,100Z','#ffd34d','#b9800f','#fff0b8',2.6,-6],
 ['M0,-74 L84,-46 C88,24 62,78 0,102 C-62,78 -88,24 -84,-46Z','#5cc6a8','#1f6f59','#c2f2e2',2.8,0],
 ['M0,-84 L28,-28 L90,-22 L46,24 L58,88 L0,58 L-58,88 L-46,24 L-90,-22 L-28,-28Z','#6fa8ff','#2549a0','#d3e5ff',2.1,4],
 ['M0,-62 A78,78 0 1 1 -.1,-62Z','#a88bff','#4b2fae','#e9dfff',2.6,14],
];
const wing=s=>`<g transform="scale(${s},1)">${path('M54,58 C116,62 130,8 118,-40 C104,-22 88,-20 78,-2 C66,18 64,40 54,58Z','#d9ccff','#4b2fae',5)}${st('M74,38 Q100,24 106,-10','#4b2fae',4)}</g>`;
const tag=([d,m,l,hi,k,y],i)=>{const top=i===5?-74:{1:-40,2:-52}[i]??-78;
 return (i===5?wing(-1)+wing(1):'')+oval(0,top-14,16,16,'none','#fff',17)+oval(0,top-14,16,16,'none',l,9)+path(d,m,'#fff',18)+path(d,m,l,7)
 +`<g transform="translate(0,${i===1?2:3}) scale(.78)">${path(d,hi,'none',0)}</g>`+print(0,y,k).replaceAll('#fff',l)
 +(i===5?`<g transform="translate(0,-52) scale(.72)">${path('M-74,8 L-84,-58 L-39,-26 L0,-76 L39,-26 L84,-58 L74,8 Q0,30 -74,8Z','#ffd15c','#a8730c',9)}</g>`:'');};
const rewards=folder('rewards'),levels=folder('levels');
await Promise.all([...Object.entries(REWARDS).map(([k,v])=>save(tile(v),`${rewards}${k}.png`)),...TAGS.map((t,i)=>save(tag(t,i),`${levels}${i+1}.png`))]);

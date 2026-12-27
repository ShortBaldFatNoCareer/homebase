// Redraws the reward pictures and the level medals. Run: npm i sharp && node tools/draw_rewards.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {path,print,st} from './wilson.mjs';
import {at,box,fade,oval,spark,thing} from './props.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const save=(svg,file)=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-128 -128 256 256" width="256" height="256">${svg}</svg>`)).png({palette:true,effort:10}).toFile(file);
// reward: [what's on it, tile from, tile to]
const REWARDS={movie:['popcorn','#7a6bd0','#5546ad'],breakfast:['pancakes','#8fd6f5','#5fb0e0'],datenight:['rose','#ffd0dd','#ffa9c2'],nap:['pillow','#5f6fc4','#3b478f'],bath:['bath','#a9e3ea','#6fc3d3'],gaming:['gamepad','#ffe08a','#ffc24d'],
 takeout:['takeout','#ffc79a','#ff9f6b'],nodishes:['dishes','#ffd6e2','#f7a9c0'],toy:['toy','#8fd9c0','#55b596'],trip:['plane','#7fd3ee','#3fa8d6'],surprise:['surprise','#ffd76b','#ffb63d'],coffee:['mug','#d9efc4','#a5d389']};
const tile=([what,a,b])=>fade(a,b,f=>box(-112,-112,224,224,f,'#fff',52,10))+st('M-84,-52 Q-82,-84 -50,-86','#fff',8).replace('/>',' opacity=".6"/>')+thing(what,0,4,1.08)+spark(74,-70,.7,'#fff')+spark(-76,72,.5,'#fff');
// his collar tag, a step fancier every few levels
const TAGS=[['#d99a63','#8a5a38','#f3c79a'],['#d6dde8','#7f8a9c','#f4f7fb'],['#ffd34d','#b9800f','#ffeaa3'],['#6fd0b5','#2b8a70','#c2f2e2'],['#7fb4ff','#2f5db8','#d3e5ff'],['#b79cff','#5a3fc0','#e9dfff']];
const tag=([m,l,hi],i)=>(i>3?[-1,1].map(s=>`<g transform="scale(${s},1)">${path('M60,52 C120,40 126,-6 112,-44 C100,-28 84,-24 76,-6 C70,14 74,34 60,52Z','#fff','#c4b3e6',5)}${st('M76,30 Q98,12 104,-18','#c4b3e6',5)}</g>`).join(''):'')
 +oval(0,-88,18,18,'none','#fff',17)+oval(0,-88,18,18,'none',l,9)+oval(0,14,84,84,m,'#fff',18)+oval(0,14,84,84,m,l,7)+oval(0,14,64,64,hi,l,4)+print(0,6,3.1).replaceAll('#fff',l)
 +Array.from({length:Math.min(i,3)},(_,k,n=Math.min(i,3))=>at((k-(n-1)/2)*44,98,.42,thing('star'))).join('')+(i===5?`<g transform="translate(0,-58) scale(.62)">${path('M-74,8 L-84,-58 L-39,-26 L0,-76 L39,-26 L84,-58 L74,8 Q0,30 -74,8Z','#ffd15c','#c98d12',9)}</g>`:'');
const rewards=folder('rewards'),levels=folder('levels');
await Promise.all([...Object.entries(REWARDS).map(([k,v])=>save(tile(v),`${rewards}${k}.png`)),...TAGS.map((t,i)=>save(tag(t,i),`${levels}${i+1}.png`))]);

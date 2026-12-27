// Redraws the parts that homebase/cards.py puts together. Run: npm i sharp && node tools/draw_cards.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {cheer,cheerPaws,loaf,pf,print,run,sitting} from './wilson.mjs';
import {at,box,cut,DAYS,dots,fade,many,tree} from './props.mjs';
const out=new URL('../homebase/assets/cards/', import.meta.url).pathname; fs.mkdirSync(out,{recursive:true});
const svg=(view,w,h,t)=>Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${view}" width="${w}" height="${h}">${t}</svg>`);
const o='paws';
const POSES={ // trimmed to him, with a white edge that keeps his black ears visible on a dark card
 cheer:sitting('stars',o,-14,{legs:[],mid:cheer,front:cheerPaws}), happy:sitting('happy',o,-10), rest:loaf('cosy',o), walk:at(800,0,1,`<g transform="scale(-1,1)">${run('happy',o,{gait:22})}</g>`), // towards the goal on the right
};
const STEP=print(0,-4,3.2);
// the hills he walks over; cards.py lays the paw prints and him on top
const TRAIL=fade('#2b2550','#a65a6a',f=>box(0,0,1120,600,f,'none',0))+dots(many(26,i=>`${(i*317+i*i*71)%1120} ${(i*89+i*i*37)%200+150},`).split(',').filter(Boolean).map((p,i)=>[...p.trim().split(' ').map(Number),1.5+i%3]))
 +pf('M0,360 Q160,250 330,340 T680,320 T1120,270 V600 H0Z','#5d4a80')+pf('M0,430 Q260,350 520,420 T1120,350 V600 H0Z','#3f6e74')
 +[[70,450,.8],[210,415,.55],[560,430,.6],[930,385,.7]].map(([x,y,k])=>at(x,y,k,tree('#4f9a78','#2f6650'))).join('')
 +pf('M0,480 Q300,420 600,470 T1120,410 V600 H0Z','#4f9a78');
await Promise.all([
 ...Object.entries(POSES).map(async([k,t])=>sharp(await sharp(svg('-60 -60 920 920',1100,1100,cut(t,13))).trim().toBuffer()).resize(420,420,{fit:'inside'}).png({palette:true,effort:10}).toFile(`${out}${k}.png`)),
 ...Object.entries(DAYS).map(([k,t])=>sharp(svg('-60 -60 120 120',480,480,t)).resize(120).png({palette:true,effort:10}).toFile(`${out}day_${k}.png`)),
 sharp(svg('-60 -60 120 120',480,480,STEP)).resize(80).png({palette:true}).toFile(`${out}step.png`),
 sharp(svg('0 0 1120 600',1120,600,TRAIL)).png({palette:true,colours:160,dither:.8,effort:10}).toFile(`${out}trail.png`),
]);

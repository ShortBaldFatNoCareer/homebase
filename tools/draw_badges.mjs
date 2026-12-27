// Redraws the achievement badges. Run: npm i sharp && node tools/draw_badges.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {path,st} from './wilson.mjs';
import {fade,oval,spark,thing} from './props.mjs';
const out=new URL('../homebase/assets/badges/', import.meta.url).pathname;
const METAL={bronze:['#e9a46c','#8f5224'],silver:['#dfe5ee','#7f8a9c'],gold:['#ffd760','#b9800f']};
// code: [metal, ribbon, face from, face to, what's on it]
const BADGES={
 first_chore:['bronze','#5b8def','#bfe6ff','#8cc8f2','broom'],
 streak7:['silver','#e5564f','#5a3a6b','#3c2750','flame'],
 streak30:['gold','#e5564f','#3f6f8f','#28506b','volcano'],
 level5:['silver','#7a5fe0','#7fd0c4','#4aa79c','star'],
 level10:['gold','#7a5fe0','#7a5fe0','#4b369f','trophy'],
 chores100:['gold','#4aa86a','#a9dcf5','#74bbdf','house'],
 workouts10:['bronze','#e5564f','#ffe3a0','#ffc861','shoe'],
 workouts50:['gold','#e5564f','#ffc9b0','#ff9f85','dumbbell'],
 first_reward:['bronze','#4aa86a','#c8f0dc','#8ad6b2','gift'],
 goal:['gold','#5b8def','#b9ecd0','#7ccf9f','target'],
 dream1:['silver','#8f7be8','#5f6fc4','#3b478f','dream'],
 dreams10:['gold','#8f7be8','#8d7fd8','#5a4ba5','book'],
 thanks10:['silver','#ef6f8e','#ffb3cf','#f587ae','thanks'],
};
const edge=n=>'M'+Array.from({length:n*2},(_,i)=>{const a=Math.PI*i/n,r=i%2?96:104;return `${(r*Math.sin(a)).toFixed(1)},${(-r*Math.cos(a)).toFixed(1)}`;}).join(' L')+'Z';
function badge([metal,ribbon,a,b,what]){const [m,l]=METAL[metal];
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-128 -112 256 256" width="256" height="256">`
 +path('M-58,56 L-78,134 L-44,120 L-22,140 L-6,70Z M58,56 L78,134 L44,120 L22,140 L6,70Z',ribbon,'#fff',7)+st('M-46,90 L-54,118 M46,90 L54,118','#fff',6).replace('/>',' opacity=".45"/>')
 +path(edge(18),m,'#fff',9)+path(edge(18),m,l,4)+fade(a,b,f=>oval(0,0,78,78,f,l,5))+st('M-58,-34 A67,67 0 0 1 -34,-58','#fff',7).replace('/>',' opacity=".7"/>')+thing(what,0,2,.84)
 +(metal==='gold'?spark(84,-70,.8,'#fff')+spark(-88,54,.6,'#fff'):'')+'</svg>';}
fs.mkdirSync(out,{recursive:true});
await Promise.all(Object.entries(BADGES).map(([code,b])=>sharp(Buffer.from(badge(b))).png({palette:true,effort:10}).toFile(`${out}${code}.png`)));

// Redraws the server's emoji and stickers. Run: npm i sharp opentype.js wawoff2 @fontsource/fredoka && node tools/draw_emoji.mjs
// Discord's limits: emoji 128x128 and 256 KB, stickers exactly 320x320 and 512 KB.
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {bone,head,heart,limb,nap,neck,path,print,run,sit,sitting,st,tail,wearHat} from './wilson.mjs';
import {at,thing} from './props.mjs';
import {label} from './lettering.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const emoji=folder('emoji'),stickers=folder('stickers');
// a white die-cut edge, so black ears show on dark mode and white fur on light mode
const cut=(t,r)=>`<filter id="cut" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur in="SourceAlpha" stdDeviation="${r/2}"/><feComponentTransfer><feFuncA type="linear" slope="14" intercept="-.6"/></feComponentTransfer><feComposite in2="SourceAlpha" operator="over" result="edge"/><feFlood flood-color="#fff"/><feComposite in2="edge" operator="in"/><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter><g filter="url(#cut)">${t}</g>`;
const page=(view,size,t,r)=>Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${view}" width="${size}" height="${size}">${cut(t,r)}</svg>`);
const face=(m,o='plain',extra='')=>['150 20 500 500',head(m,o)+extra,16];
const item=t=>['-88 -88 176 176',t,6];
const zs=(x,y,k)=>[[0,0,1],[58,-56,1.4]].map(([dx,dy,s])=>path(`M0,0 H34 V9 L15,31 H35 V42 H-2 V33 L18,11 H0Z`,'#5f6fc4','none',0).replace('<path',`<path transform="translate(${x+dx*k},${y+dy*k}) scale(${s*k})"`)).join('');
const TALL='150 -40 500 500'; // room for a hat
const EMOJI={
 wilson_happy:face('happy'),wilson_love:face('love'),wilson_wow:face('stars'),wilson_wink:face('wink'),wilson_lol:face('zoomies').with(0,'130 0 540 540'),wilson_cosy:face('cosy'),wilson_hmm:face('curious'),wilson_proud:face('proud'),
 wilson_cool:face('content','shades'),wilson_party:face('joy','party').with(0,TALL),wilson_king:face('proud','crown').with(0,TALL),wilson_chef:[TALL,head('joy')+wearHat('chef'),15],wilson_sleepy:face('sleepy','plain',zs(560,130,1.5)).with(0,'170 -50 560 560'),
 paw:item(print(0,-6,4.6).replaceAll('#fff','#7a5fe0')),bone:item(at(0,2,.82,bone.replace('/>',' stroke="#c9a878" stroke-width="8"/>'),-24)),treat_coin:item(thing('coin',0,0,1.18)),bowl:item(thing('bowl',0,-8,1.05)),
 broom:item(thing('broom',0,0,1.05)),gift:item(thing('gift',0,6,1.12)),house:item(thing('house',0,4,1.16)),love_note:item(thing('envelope',0,0,1.12)),flame:item(thing('flame',0,2,1.12)),star:item(thing('star',0,2,1.2)),
 heart:item(heart('#ef5f86')(0,4,4)),dream:item(thing('dream',0,8,.98)),dinner:item(thing('pot',0,18,.95)),groceries:item(thing('bag',0,16,.84)),workout:item(thing('dumbbell',0,0,1)),bill:item(thing('bill',0,2,1.15)),calendar:item(thing('calendar',0,2,1.2)),
};
const say=(words,y,size,fill)=>label(words,400,y,size,fill,{middle:true,edge:'#fff',sw:size/3.2});
const arms=limb('M474,500 C530,510 586,470 616,420',622,408,30)+limb('M326,500 C270,510 214,470 184,420',178,408,-30);
const STICKERS={
 good_job:sitting('stars','paws',-14,[])+arms+say('Good job!',800,150,'#7a5fe0'),
 love_you:sitting('love','paws',-10)+heart('#ef5f86')(150,250,4)+heart('#ef5f86')(660,200,3)+say('Love you',800,160,'#e2445c'),
 thank_you:sitting('joy','paws',-10,[])+thing('envelope',400,540,1.7)+limb('M312,500 L280,546',284,560,20)+limb('M488,500 L520,546',516,560,-20)+say('Thank you',800,150,'#2f8f9e'),
 on_my_way:at(-60,60,.98,run('zoomies','paws'))+say('On my way',800,142,'#e5703a'),
 goodnight:nap('sleepy','paws')+zs(560,330,1.9)+say('Goodnight',800,150,'#5f6fc4'),
};
const wag=i=>{const a=Math.sin(i*Math.PI/4);return ['60 60 680 680',tail(-6+22*a)+sit('paws')+`<g transform="rotate(${-2.5*a} 400 420)">${neck('paws')}${head('happy','paws')}</g>`,16];};
const dash=i=>{const a=Math.sin(i*Math.PI/4);return ['60 -10 800 800',`<g transform="translate(0,${60-34*Math.abs(a)}) rotate(${5*a} 460 400)">${run('zoomies','paws')}</g>`,18];};
const still=([view,t,r],size,file)=>sharp(page(view,size*2,t,r)).resize(size).png({palette:true,effort:10}).toFile(file);
const moving=async(frame,file)=>{const f=await Promise.all(Array.from({length:8},(_,i)=>sharp(page(frame(i)[0],256,frame(i)[1],frame(i)[2])).resize(128).png().toBuffer()));
 await sharp(f,{join:{animated:true}}).gif({delay:Array(8).fill(70),loop:0,colours:96}).toFile(file);};
await Promise.all([...Object.entries(EMOJI).map(([k,v])=>still(v,128,`${emoji}${k}.png`)),...Object.entries(STICKERS).map(([k,t])=>still(['-40 4 880 880',t,18],320,`${stickers}${k}.png`)),
 moving(wag,`${emoji}wilson_wag.gif`),moving(dash,`${emoji}wilson_zoomies.gif`)]);

import assert from "node:assert/strict";
class Param { value=1; setValueAtTime(v){this.value=v} cancelScheduledValues(){} }
class Node { connect(){} disconnect(){} }
const started=[], stopped=[];
class Src extends Node { buffer=null; onended=null; start(t){started.push(t)} stop(){stopped.push(this); this.onended?.()} }
class Ctx { currentTime=1; destination={}; createGain(){const g=new Node(); g.gain=new Param(); return g}
  createAnalyser(){const a=new Node(); a.fftSize=512; a.getByteTimeDomainData=(b)=>b.fill(200); return a}
  createBufferSource(){return new Src()} createBuffer(ch,n,rate){const d=new Float32Array(n);return {duration:n/rate,getChannelData:()=>d}}
  decodeAudioData(){return Promise.reject(new Error("x"))} }
const { TtsPlayer } = await import(process.env.PLAYER_JS ?? "./out/player.js");
function wav(n, rate=22050){const b=new ArrayBuffer(44+n*2),v=new DataView(b),w=(o,s)=>[...s].forEach((c,i)=>v.setUint8(o+i,c.charCodeAt(0)));
 w(0,"RIFF");w(8,"WAVE");w(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,rate,true);v.setUint16(34,16,true);w(36,"data");v.setUint32(40,n*2,true);return b}
const p = new TtsPlayer(new Ctx());
p.push(wav(100)); assert.equal(started.length, 0, "no tts.start → dropped");
p.begin("u1","wav",null); p.push(wav(22050)); p.push(new ArrayBuffer(22050*2));   // header frame + headerless continuation
assert.equal(started.length, 2); assert.ok(Math.abs(started[1]-(started[0]+1))<1e-9, "gapless: 2nd starts when 1st ends");
assert.ok(p.playing); assert.ok(p.level()>0);
p.stopAll(); assert.equal(stopped.length, 2); assert.equal(p.playing, false); assert.equal(p.level(), 0);
p.push(wav(100)); assert.equal(started.length, 2, "late frames after barge-in dropped");
p.begin("u2","linear16",16000); p.push(new ArrayBuffer(3200)); assert.equal(started.length, 3, "raw linear16 plays");
console.log("player harness OK");

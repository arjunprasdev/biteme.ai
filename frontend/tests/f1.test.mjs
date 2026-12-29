import test from 'node:test';
import assert from 'node:assert/strict';
import {decodeFrame,consume} from '../src/lib/runtime/sse.ts';
const event = {v:1,task_id:'t',seq:1,type:'card',ts:'2026-01-01',data:{}};
test('ignores keepalive and parses envelope',()=>{assert.equal(decodeFrame(': ping'),null);assert.deepEqual(decodeFrame('id: 1\ndata: '+JSON.stringify(event)),event);});
test('reassembles fragmented UTF8 and CRLF frames',async()=>{const b=new TextEncoder().encode('data: '+JSON.stringify(event)+'\r\n\r\n');const stream=new ReadableStream({start(c){c.enqueue(b.slice(0,13));c.enqueue(b.slice(13));c.close();}});const got=[];await consume(stream,async e=>{got.push(e);return true;});assert.deepEqual(got,[event]);});
test('rejects invalid seq',()=>assert.throws(()=>decodeFrame('data: '+JSON.stringify({...event,seq:0}))));

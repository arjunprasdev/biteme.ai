import { useEffect, useState } from 'react';
import { account } from '../lib/runtime/client';
import { read, write, remove } from '../lib/runtime/store';
import { useAction, queueConfirmedLog } from '../lib/runtime/useAction';
import type { Slot } from '../lib/runtime/contracts';
type Draft = {text:string; slot:Slot; key:string; card?:{draft_id:string; items:Record<string,unknown>[]; local_date?:string; slot?:Slot}};
export default function RuntimeLog() {
  const [owner,setOwner] = useState(''), [draft,setDraft] = useState<Draft|null>(null), [message,setMessage] = useState(''), [busy,setBusy] = useState(false);
  const action = useAction('draft_log');
  useEffect(()=>{let live=true;void account().then(async id=>{const old=await read<Draft>(`${id}:draft:log`);if(live){setOwner(id);setDraft(old??{text:'',slot:'lunch',key:crypto.randomUUID()});}}).catch(e=>{if(live)setMessage(String(e));});return()=>{live=false;};},[]);
  const save = async(next:Draft)=>{setDraft(next); await write(`${owner}:draft:log`,next);};
  const review = async()=>{if(!draft)return;setBusy(true);setMessage('');try{const r=await action.mutateAsync({key:draft.key,args:{text:draft.text,slot:draft.slot}});const card=r.result.card as Draft['card'];if(!card?.draft_id||!Array.isArray(card.items)){setMessage('Draft is not ready. Check background activity.');return;}await save({...draft,card});}catch(e){setMessage((e as Error).message);}finally{setBusy(false);}};
  const confirm = async()=>{if(!draft?.card)return;setBusy(true);try{await queueConfirmedLog(draft.card.draft_id,`confirm:${draft.card.draft_id}`);await remove(`${owner}:draft:log`);setDraft({text:'',slot:'lunch',key:crypto.randomUUID()});setMessage('Saved to queue. Meal is logged only after server confirmation.');}catch(e){setMessage((e as Error).message);}finally{setBusy(false);}};
  return <details className="card"><summary>Resumable meal log</summary>{draft && <div className="stack"><label>Meal description<textarea className="input" value={draft.text} maxLength={500} disabled={busy} onChange={e=>void save({...draft,text:e.target.value,key:crypto.randomUUID(),card:undefined}).catch(e=>setMessage(String(e)))}/></label><label>Meal slot<select value={draft.slot} disabled={busy} onChange={e=>void save({...draft,slot:e.target.value as Slot,key:crypto.randomUUID(),card:undefined}).catch(e=>setMessage(String(e)))}>{['breakfast','lunch','snack','dinner'].map(s=><option key={s}>{s}</option>)}</select></label><button className="btn" disabled={busy||!draft.text.trim()} onClick={()=>void review()}>Review draft online</button>{draft.card && <div className="stack"><b>Review {draft.card.slot} · {draft.card.local_date}</b>{draft.card.items.map((item,i)=><div key={i}>{String(item.name??'Food')} · {String(item.servings??'')} serving(s)</div>)}<button className="btn btn-primary" disabled={busy} onClick={()=>void confirm()}>Confirm meal (queues if offline)</button></div>}</div>}{message&&<p role="status">{message}</p>}</details>;
}

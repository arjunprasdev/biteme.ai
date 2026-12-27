import { useQuery,useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { useToast } from "../../components/ui";
import { SourceBadge,DishToken } from "../../design-system/Food";
export default function HabitsPage(){
 const habits=useQuery({queryKey:["habits"],queryFn:api.habits}),meals=useQuery({queryKey:["timeline"],queryFn:()=>api.meals(28)});
 const qc=useQueryClient(),toast=useToast();
 async function feedback(id:string,accurate:boolean){try{await api.feedback(id,accurate);await Promise.all(["habits","today","next"].map(key=>qc.invalidateQueries({queryKey:[key]})));toast(accurate?"Thanks. This pattern can guide your picks.":"This pattern will no longer guide your picks.")}catch(e){toast((e as Error).message)}}
 return <main className="stack"><header><span className="eyebrow">Your habits</span><h1 className="page-title">Habit Garden</h1></header>
 <section className="living-hero"><img className="scene" width="360" height="260" alt="" src={"/illustrations/garden-"+(habits.data?.stats.confidence??"cold")+".svg"}/><h2>{Number(habits.data?.stats.days_logged_28||0)} logged days</h2><p className="sub">Growth reflects how much you've shared, not a health score.</p></section>
 <h2>Your Food DNA</h2>{habits.isPending?<div className="shimmer" style={{height:72}}/>:habits.isError?<button onClick={()=>habits.refetch()}>Retry patterns</button>:habits.data?.insights.map(i=><section className="spread stack" key={i.id}><p>{i.text}</p>
 {i.id!=="cold_start"&&<><small>{i.accurate===false?"Not used for recommendations":"Based on your meal history"}</small>{i.meal_ids?.length && <details><summary>Meals behind this pattern</summary>{meals.data?.filter(m=>i.meal_ids?.includes(m.id)).map(m=><p key={m.id}><a href={"#meal-"+m.id}>{new Date(m.eaten_at).toLocaleDateString()} · {m.items.map(it=>it.name).join(", ")}</a></p>)}</details>}<div className="chips"><button className="chip" aria-pressed={i.accurate===true} onClick={()=>feedback(i.id,true)}>This is right</button><button className="chip" aria-pressed={i.accurate===false} onClick={()=>feedback(i.id,false)}>Not really</button></div></>}</section>)}
 <h2>This week</h2><p className="sub">{Number(habits.data?.stats.days_logged_7||0)} days with meals logged. <Link to="/today">View daily nutrition</Link></p>
 <h2>Food timeline</h2>{meals.isError?<button onClick={()=>meals.refetch()}>Retry meal history</button>:meals.isPending?<div className="shimmer" style={{height:80}}/>:!meals.data.length?<p>No confirmed meals yet.</p>:meals.data.map(m=><section className="spread stack" id={"meal-"+m.id} key={m.id}><span className="eyebrow">{new Date(m.eaten_at).toLocaleDateString()} · {m.slot}</span>{m.items.map((i,j)=><div className="row" key={i.id??j}><DishToken dish={i}/><div><b>{i.name}</b><p>{i.servings} serving(s) · {Math.round(i.nutrition.kcal)} kcal</p><SourceBadge source={i.provenance}/></div></div>)}</section>)}</main>;
}

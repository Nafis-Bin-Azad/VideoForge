"use client";
import {Suspense,useCallback,useEffect,useRef,useState} from "react";
import {useSearchParams} from "next/navigation";
import {ApiError,Project,words} from "./studio";
import {Studio} from "./store";
import {PLACES,Rail} from "./shell";
import Home from "./home";
import Wizard from "./wizard";
import Workspace from "./workspace";
import Library from "./library";
import Settings from "./settings";
import Pictures from "./pictures";
import Clips from "./clips";
import Assets from "./assets";
import Models from "./models";
import Queue from "./queue";
import {Alert} from "./ui";
import "./studio.css";

const FIXED=new Set<string>(["new",...PLACES.map(p=>p[0])]);
/** Addresses from earlier versions still open the right place. */
const MOVED:Record<string,string>={tools:"pictures"};
const read=()=>{const p=new URLSearchParams(location.search).get("p")||"";return MOVED[p]||p};

/** The address holds the open place or film (?p=id), so reload and the back button work. */
export default function ProductionStudio(){
  return <Suspense><Films/></Suspense>;
}
function Films(){
  const [place,setPlace]=useState<string>();
  const [studio,setStudio]=useState<Studio>();
  const [message,setMessage]=useState("");
  const begin=useRef("");
  const tell=useCallback((e:unknown)=>setMessage(words(e)),[]);
  useEffect(()=>{
    const back=()=>setPlace(read());
    window.addEventListener("popstate",back);
    return ()=>window.removeEventListener("popstate",back);
  },[]);
  const query=useSearchParams();
  useEffect(()=>setPlace(read()),[query]);
  const go=useCallback((to:string)=>{setMessage("");history.pushState(null,"",to?"/studio?p="+to:"/studio");setPlace(to)},[]);
  const film=place!==undefined&&!FIXED.has(place)?place:"";
  useEffect(()=>{
    setStudio(undefined);
    if(!film)return;
    let live=true,failed=false,again:ReturnType<typeof setTimeout>;
    const load=()=>Studio.open(film).then(x=>{if(!live)return;setStudio(x);if(failed)setMessage("");if(begin.current===film){begin.current="";x.attempt(x.run("produce"))}}).catch(e=>{
      if(!live)return;
      if(e instanceof ApiError&&e.status===404){go("");setMessage("That film was not found.");return}
      tell(e);failed=true;
      again=setTimeout(load,4000);
    });
    void load();
    return ()=>{live=false;clearTimeout(again)};
  },[film,go,tell]);
  const at={go,tell};
  return <div className="vf"><Rail place={place??"-"} go={go}/><div className="stageview">
    {message&&<Alert text={message} close={()=>setMessage("")}/>}
    {place===""&&<Home {...at}/>}
    {place==="new"&&<Wizard cancel={()=>go("")} tell={tell} created={(p:Project,start)=>{begin.current=start?p.id:"";go(p.id)}}/>}
    {place==="pictures"&&<Pictures {...at}/>}
    {place==="videos"&&<Clips {...at}/>}
    {place==="characters"&&<Library {...at}/>}
    {place==="assets"&&<Assets {...at}/>}
    {place==="models"&&<Models {...at}/>}
    {place==="queue"&&<Queue {...at}/>}
    {place==="settings"&&<Settings {...at}/>}
    {film&&(studio?<Workspace key={film} studio={studio}/>:<p className="opening">Opening the film…</p>)}
  </div></div>;
}

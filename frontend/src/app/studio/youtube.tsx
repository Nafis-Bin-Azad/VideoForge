"use client";
import {useState} from "react";
import {Check,Download,ImagePlus} from "lucide-react";
import {base} from "./studio";
import {Block,Props} from "./research";
import {CopyButton} from "./ui";

/** Words are drawn on the stored picture, so new ones need no model. Sent when the box is left. */
function Words({text,number,save}:{text:string;number:number;save:(text:string)=>void}){
  const [value,set]=useState<string>();
  return <input data-local aria-label={`Words on thumbnail ${number}`} maxLength={60} placeholder="No words" value={value??text} onChange={e=>set(e.target.value)} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();else if(e.key==="Escape")set(undefined)}} onBlur={()=>{if(value!==undefined&&value.trim()!==text)save(value.trim());set(undefined)}}/>;
}
/** YouTube cuts titles off after about 60 characters in most lists. */
const SHORT=60;
export default function YouTube({cut,studio,working,media}:Props){
  const p=cut.publish,[tag,setTag]=useState(""),[wish,setWish]=useState("");
  const set=(x:Partial<typeof p>)=>studio.part("publish",x),run=(a:string,extra={})=>studio.attempt(studio.run(a,extra));
  const ready=cut.shots.length>0,letters=[...p.title].length,tags=p.tags.join(", ");
  const add=()=>{const fresh=tag.split(",").map(t=>t.trim().replace(/^#/,"")).filter(t=>t&&!p.tags.includes(t));if(fresh.length)set({tags:[...p.tags,...fresh].slice(0,30)});setTag("")};
  return <div className="page"><p className="lead">Everything for the upload page. Nothing is uploaded from here: copy the texts and download the thumbnail.</p>
    <div className="columns"><div>
    <Block title="Title" actions={<button className={p.titles.length?"":"primary"} disabled={working||!ready} title={ready?undefined:"Write the script first"} onClick={()=>run("publish")}>{p.titles.length?"Write new texts":"Write title, description and tags"}</button>}>
      <label><span className="labelrow">Chosen title<b data-long={letters>SHORT||undefined}>{letters} of 100</b></span><input maxLength={100} value={p.title} placeholder={cut.title} onChange={e=>set({title:e.target.value})}/>{letters>SHORT&&<small>Longer than {SHORT} characters. The end is cut off in most lists.</small>}</label>
      {p.titles.length>0&&<div className="options" role="group" aria-label="Title ideas">{p.titles.map(t=><button type="button" key={t} aria-pressed={p.title===t} onClick={()=>set({title:t})}>{p.title===t&&<Check size={13}/>}<span>{t}</span><b data-long={[...t].length>SHORT||undefined}>{[...t].length}</b></button>)}</div>}
      <div className="bar"><CopyButton text={p.title} label="Copy title"/></div></Block>
    <Block title="Description"><label><span className="labelrow">Text with chapters and sources<b>{p.description.length.toLocaleString("en")} of 5,000</b></span><textarea rows={14} maxLength={5000} value={p.description} onChange={e=>set({description:e.target.value})}/></label>
      <div className="bar"><CopyButton text={p.description} label="Copy description"/><a className="button" href={`${base}${studio.path}/publish.txt`} download="youtube.txt"><Download size={13}/>Download all texts</a></div></Block>
    <Block title="Tags"><div className="chips" role="group" aria-label="Tags">{p.tags.map(t=><button type="button" key={t} aria-label={"Remove tag "+t} title="Remove" onClick={()=>set({tags:p.tags.filter(x=>x!==t)})}>{t} ×</button>)}{!p.tags.length&&<span>No tags yet</span>}</div>
      <form className="ask" onSubmit={e=>{e.preventDefault();add()}}><label>Add tags<input data-local value={tag} placeholder="history, ice age" onChange={e=>setTag(e.target.value)}/></label><button disabled={!tag.trim()||p.tags.length>=30}>Add</button></form>
      <div className="bar"><CopyButton text={tags} label="Copy tags"/><span>{tags.length} of about 500 characters</span></div></Block>
  </div><div>
    <Block title="Thumbnail" note="1280 × 720, three clearly different ideas." actions={<button className={p.thumbnails.length?"":"primary"} disabled={working||!ready} onClick={()=>run("thumbnails",wish.trim()?{instruction:wish.trim()}:{})}>{p.thumbnails.length?"Make three new ones":"Make three thumbnails"}</button>}>
      <label>Wishes for new thumbnails<input data-local maxLength={1000} value={wish} placeholder="A lion behind Suri, with the words: No word for this" onChange={e=>setWish(e.target.value)}/></label>
      {!p.thumbnails.length&&<div className="none"><ImagePlus size={24}/><p>No thumbnails yet.</p></div>}
      {p.thumbnails.map((t,i)=>{const key=t.asset||t.picture,on=!!key&&p.thumbnail===key;return <figure className="thumbchoice" data-on={on||undefined} key={key||i}>{key?<img alt={`Thumbnail ${i+1}${t.text?`: ${t.text}`:""}`} src={media(key)}/>:<div className="blank">Not finished</div>}
        <figcaption className="bar"><button type="button" aria-pressed={on} disabled={!key} className={on?"primary":""} onClick={()=>set({thumbnail:on?"":key})}>{on?<><Check size={13}/>Chosen</>:"Choose"}</button>{t.picture?<Words text={t.text} number={i+1} save={text=>studio.attempt(studio.request(`/thumbnails/${i}`,{text}))}/>:<span>{t.text}</span>}<div className="spacer"/>
          {t.asset&&<a className="button" href={media(t.asset)} download={`thumbnail-${i+1}${t.asset.slice(t.asset.lastIndexOf("."))}`}><Download size={13}/>Download</a>}{t.picture&&t.picture!==t.asset&&<a className="button" href={media(t.picture)} download={`thumbnail-${i+1}-without-text${t.picture.slice(t.picture.lastIndexOf("."))}`}>Without text</a>}</figcaption></figure>})}</Block>
  </div></div></div>;
}

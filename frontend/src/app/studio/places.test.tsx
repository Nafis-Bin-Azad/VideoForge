import {StrictMode} from "react";
import {act,cleanup,fireEvent,render,screen,waitFor,within} from "@testing-library/react";
import {afterEach,beforeEach,expect,it,vi} from "vitest";
import {catalog,job} from "./fake";
import {camera,change,layerAt,passing,vary} from "./frame";
import Library from "./library";
import Models from "./models";
import Pictures,{build,readList} from "./pictures";
import Queue from "./queue";
import {briefs} from "./results";
import {Rail} from "./shell";
import StageEditor from "./stage-editor";
import Wizard from "./wizard";
import Settings from "./settings";
import {Studio} from "./store";
import {frontRange,moveEffect,trimFront} from "./timeline";
import {Generation,layer,person,PictureSpec,prop,shot,stage,thing} from "./studio";
import Workspace,{attention} from "./workspace";
import {doubts} from "./script";
import {newCut,pid,server} from "./test-server";

beforeEach(()=>{history.replaceState(null,"","/");sessionStorage.clear();Element.prototype.scrollIntoView=()=>{};HTMLMediaElement.prototype.pause=()=>{};HTMLMediaElement.prototype.load=()=>{}});
afterEach(()=>{cleanup();vi.useRealTimers();vi.unstubAllGlobals()});
const go=()=>{},made=(i:number,extra:Partial<Generation>={}):Generation=>({id:"g"+i,project:pid,asset:`g${i}.png`,url:`/x/g${i}.png`,kind:"picture",model:"flux2_klein_4b",prompt:"Fox "+i,seed:i,seconds:8,width:1024,height:576,created:"2026-12-22 09:00:00",favorite:false,reason:"",parent:"",...extra});
const card=(name:string,extra={})=>({...person(name),kind:"character",source:"studio",...extra});
const FORM={prompt:"",many:"",json:"",way:"one",model:"auto",also:[],aspect:"16:9",size:"standard",seed:null,steps:null,negative:"",style:"",count:1,edit:false,references:[],people:[]} as Parameters<typeof build>[0];

it("keeps every letter typed into a library card and saves it once",async()=>{
  const db=server([]);db.people=[card("Scout")];
  render(<Library go={go} tell={()=>{}}/>);
  fireEvent.click(await screen.findByText("Scout"));
  const box=await screen.findByLabelText("Overall look");
  for(const v of ["r","ro","rou","round head"])fireEvent.change(box,{target:{value:v}});
  expect(box).toHaveValue("round head");
  fireEvent.blur(box);
  await waitFor(()=>expect(db.people[0].look).toBe("round head"));
  expect(db.sent.filter(x=>"look" in x.body)).toHaveLength(1);
  expect(box).toHaveValue("round head");
});
it("asks before a library card is removed and offers to bring it back",async()=>{
  const db=server([]);db.people=[card("Scout")];
  render(<Library go={go} tell={()=>{}}/>);
  fireEvent.click(await screen.findByText("Scout"));
  fireEvent.click(await screen.findByText("Remove from the library"));
  expect(db.people).toHaveLength(1);
  fireEvent.click(within(screen.getByRole("dialog",{name:"Remove Scout?"})).getByText("Remove"));
  expect(await screen.findByText("Scout was removed.")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Undo"));
  await waitFor(()=>expect(db.sent.some(x=>x.path.endsWith("/restore"))).toBe(true));
});
it("removes a saved key and offers only models that can look at pictures",async()=>{
  const db=server([]);
  db.assistants=[{id:"ollama",name:"Ollama",installed:true,version:"",uses:[],note:"",setup:"",config:null,models:["qwen3:14b","gemma3:12b"],vision:"gemma3:12b"}];
  render(<Settings go={go} tell={()=>{}}/>);
  fireEvent.click(await screen.findByText("Remove key"));
  fireEvent.click(within(screen.getByRole("dialog")).getByText("Remove key"));
  await waitFor(()=>expect(db.settings.has_gemini).toBe(false));
  expect(db.sent.at(-1)?.path).toBe("/settings");
  const sees=await screen.findByLabelText(/Checks pictures/);
  expect(within(sees).queryByText("qwen3:14b")).toBeNull();
});
it("shows the exact commercial sentence before a gated licence can be accepted, and the size before an install",async()=>{
  const db=server([]);
  render(<Models go={go} tell={()=>{}}/>);
  const row=()=>screen.getByRole("article",{name:"FLUX 3 Image Klein"});
  await screen.findByRole("article",{name:"FLUX 3 Image Klein"});
  expect(within(row()).getByText("Not measured on this PC yet")).toBeInTheDocument();
  expect(within(row()).queryByText(/^Install/)).toBeNull();
  fireEvent.click(within(row()).getByText("Read and accept the licence"));
  const box=screen.getByRole("dialog");
  expect(box.querySelector("blockquote")?.textContent).toBe(catalog().models.find(m=>m.id==="flux3_klein")!.license.commercial);
  expect(within(box).getByText("Accept")).toBeDisabled();
  fireEvent.click(within(box).getByRole("checkbox"));
  fireEvent.click(within(box).getByText("Accept"));
  fireEvent.click(await within(row()).findByText("Install (11.0 GB)"));
  expect(db.calls.some(c=>c.endsWith("/install"))).toBe(false);
  fireEvent.click(within(screen.getByRole("dialog")).getByText("Download 11.0 GB"));
  await waitFor(()=>expect(db.queue[0]?.action).toBe("install"));
});
it("turns prompts, models and variations into one request",()=>{
  const models=catalog().models;
  const items=build({...FORM,way:"many",many:"A fox\n\n A street ",also:["z_image_base"],count:2,seed:7,negative:"text",model:"flux2_klein_4b"},models);
  expect(items).toHaveLength(8);
  expect(items.slice(0,4).map(i=>[i.model,i.seed,i.negative])).toEqual([["flux2_klein_4b",7,""],["flux2_klein_4b",8,""],["z_image_base",7,"text"],["z_image_base",8,"text"]]);
  expect(build({...FORM,way:"json",json:'["A",{"prompt":"B","aspect":"1:1","seed":3}]'})).toMatchObject([{prompt:"A",aspect:"16:9"},{prompt:"B",aspect:"1:1",seed:3}] as Partial<PictureSpec>[]);
  expect(()=>readList("[1")).toThrow(/not valid JSON/);
  expect(()=>readList('{"a":1}')).toThrow(/Paste a list/);
});
it("sends a picture to the queue and compares results by what differs",async()=>{
  const db=server([]);db.made=[made(1),made(2,{model:"z_image_base"})];
  render(<Pictures go={go} tell={()=>{}}/>);
  const button=await screen.findByRole("button",{name:"Make the picture"});
  expect(button).toBeDisabled();
  fireEvent.change(screen.getByLabelText("What the picture shows"),{target:{value:"A fox"}});
  fireEvent.click(button);
  await waitFor(()=>expect(db.sent.find(x=>x.path==="/generate/pictures")?.body.items).toHaveLength(1));
  for(const box of await screen.findAllByLabelText("Choose for comparison"))fireEvent.click(box);
  fireEvent.click(screen.getByText("Compare side by side"));
  const table=await within(screen.getByRole("dialog",{name:"Side by side"})).findByRole("table");
  expect(within(table).getByRole("rowheader",{name:"Model"})).toBeInTheDocument();
  expect(within(table).queryByRole("rowheader",{name:"Size"})).toBeNull();
});
it("shows every job with one request and tries a failed one again",async()=>{
  const db=server([]);
  db.queue=[job({id:"f",status:"failed",message:"Out of graphics memory",project_title:"Fire"}),job({id:"r",status:"running",progress:40,project_title:"Ice"})];
  render(<Queue go={go} tell={()=>{}}/>);
  expect(await screen.findByText(/Out of graphics memory/)).toBeInTheDocument();
  expect(screen.getByText("Ice")).toBeInTheDocument();
  expect(db.calls.every(c=>c.startsWith("GET /jobs"))).toBe(true);
  fireEvent.click(screen.getByText("Try again"));
  await waitFor(()=>expect(db.calls).toContain("POST /jobs/f/retry"));
});

it("trims the front without moving what is heard",()=>{
  const s=shot("one",{duration:4,audio:"a.wav",audio_offset:1,sounds:[{asset:"p.wav",at:2,gain:1,name:""}]});
  expect(frontRange(s)).toEqual([-1,3.5]);
  expect(trimFront(s,.5)).toEqual({duration:3.5,audio_offset:1.5,sounds:[{asset:"p.wav",at:1.5,gain:1,name:""}]});
  expect(trimFront(s,-1)).toMatchObject({duration:5,audio_offset:0});
});
it("moves an effect in time and into the shot that is on screen then",()=>{
  const pop={asset:"p.wav",at:1,gain:.5,name:"Pop"},a=shot("a",{duration:4,sounds:[pop]}),b=shot("b",{duration:4}),c=shot("c",{duration:4,approved:true});
  const list=[a,b,c],starts=[0,4,8];
  expect(moveEffect(list,starts,a.id,0,2.5)).toEqual({shots:{[a.id]:{sounds:[{...pop,at:2.5}]}}});
  expect(moveEffect(list,starts,a.id,0,5)).toEqual({shots:{[a.id]:{sounds:[]},[b.id]:{sounds:[{...pop,at:1}]}}});
  // An approved shot never receives anything. The effect stops at the end of its own shot.
  expect(moveEffect(list,starts,a.id,0,9)).toEqual({shots:{[a.id]:{sounds:[{...pop,at:3.9}]}}});
  const old=shot("d",{duration:4,effect:"o.wav",effect_gain:.8});
  expect(moveEffect([old],[0],old.id,-1,1)).toEqual({shots:{[old.id]:{effect:"",sounds:[{asset:"o.wav",at:1,gain:.8,name:""}]}}});
});
it("follows the renderer for transitions, mirrored moves and layers",()=>{
  const s=shot("",{transition:"slide"});
  expect([change(s,0,24,true),change(s,.25,24,false),change(s,.5,24,false)]).toEqual([undefined,.5,undefined]);
  expect(passing("slide",.5)).toEqual({now:{clipPath:"inset(0 0 0 50.00%)"},under:true,old:"translateX(-50.00%)"});
  expect(passing("black",.25,true).veil).toEqual(["#000",.75]);
  const push=()=>shot("",{motion:"push"});
  expect(vary([push(),push(),push()])).toEqual([false,true,false]);
  expect(camera(push(),0,true)).toMatchObject({x:.66,y:.38});
  const pop={...layer(),enter:"pop",scale:.4};
  expect(layerAt(pop,0,4).scale).toBeCloseTo(.012);
  expect(layerAt(pop,.5,4).scale).toBeCloseTo(.4);
  expect(layerAt({...layer(),x:.2,end_x:.2,enter:"slide",scale:.3},0,4).x).toBeCloseTo(-.2);
});
it("opens a film where the next decision waits",()=>{
  const cut=newCut([]);
  expect(attention(cut)).toBe("Script");
  expect(attention({...cut,dossier:{...cut.dossier,angles:["A"]}})).toBe("Research");
  const full=shot("a",{visual:"v.png",audio:"a.wav"});
  expect(attention({...cut,shots:[shot("a")]})).toBe("Storyboard");
  expect(attention({...cut,shots:[full]})).toBe("Timeline");
  expect(attention({...cut,shots:[full]},job({status:"review",message:"Review narrate before continuing"}))).toBe("Audio");
  expect(attention({...cut,shots:[full]},job({status:"completed",action:"export"}))).toBe("YouTube");
  const found=doubts(["Shot 2 · No source","General remark"]);
  expect([found.by.get(1)?.[0].text,found.rest[0].text]).toEqual(["No source","General remark"]);
});
it("merges changes to one element and one part of the page text with newer work",async()=>{
  const db=server([shot("one")]),cave=thing("place","Cave"),map=thing("map","Map");
  db.cut.elements=[cave,map];
  const studio=await Studio.open(pid);
  studio.thing(cave.id,{look:"Wide and dry"});
  studio.part("publish",{title:"Mine"});
  // A job finished in between.
  db.cut.elements=[cave,{...map,sheet:"map.png"}];db.cut.publish={...db.cut.publish,tags:["fire"]};db.rev++;
  await studio.refresh();
  expect(await studio.flush()).toBe(true);
  expect(db.cut.elements.map(e=>[e.look,e.sheet])).toEqual([["Wide and dry",""],["","map.png"]]);
  expect([db.cut.publish.title,db.cut.publish.tags]).toEqual(["Mine",["fire"]]);
});
it("adds a built-in sound and sets the words of a thumbnail through the engine",async()=>{
  const db=server([shot("one",{visual:"v.png"})]);
  db.cut.publish.thumbnails=[{asset:"t.png",picture:"u.png",text:"OLD",prompt:""}];
  render(<Workspace studio={await Studio.open(pid)}/>);
  fireEvent.click(screen.getByRole("tab",{name:/^Storyboard/}));
  fireEvent.click(screen.getByText("Sound effects"));
  const list=await screen.findByLabelText("Add a built-in effect");
  await waitFor(()=>expect(list).not.toBeDisabled());
  await act(async()=>{fireEvent.change(list,{target:{value:"pop"}})});
  await waitFor(()=>expect(db.cut.shots[0].sounds[0]?.name).toBe("Pop"));
  fireEvent.click(screen.getByRole("tab",{name:/^YouTube/}));
  const words=screen.getByLabelText("Words on thumbnail 1");
  fireEvent.change(words,{target:{value:"NEW"}});
  await act(async()=>{fireEvent.blur(words)});
  await waitFor(()=>expect(db.cut.publish.thumbnails[0].text).toBe("NEW"));
});
it("offers the voices of the chosen engine and changes both together",async()=>{
  const db=server([shot("one")]),studio=await Studio.open(pid);
  render(<Workspace studio={studio}/>);
  fireEvent.click(screen.getByRole("tab",{name:/^Audio/}));
  const voices=()=>[...(screen.getByLabelText(/^Narrator/) as HTMLSelectElement).options].map(o=>o.value);
  expect(voices()).not.toContain("am_ryan");
  fireEvent.click(screen.getByRole("button",{name:/^Qwen3/}));
  expect(voices()).toEqual(["am_aiden","am_ryan"]);
  await act(async()=>{await studio.flush()});
  expect(db.cut).toMatchObject({voice_engine:"qwen3",voice:"am_aiden"});
  fireEvent.change(screen.getByLabelText(/^Narrator/),{target:{value:"am_ryan"}});
  // Kokoro has no Ryan and would stop there.
  fireEvent.click(screen.getByRole("button",{name:/^Kokoro/}));
  await act(async()=>{await studio.flush()});
  expect(db.cut).toMatchObject({voice_engine:"kokoro",voice:"am_michael"});
});
it("keeps the voice of a format that speaks with Qwen3",async()=>{
  const db=server([]);
  db.presets=[{id:"q",name:"Quiet",description:"",cut:{voice_engine:"qwen3",voice:"am_ryan"}}];
  render(<Wizard cancel={()=>{}} created={()=>{}} tell={()=>{}}/>);
  await screen.findByRole("radio",{name:/Quiet/});
  await waitFor(()=>expect(screen.getByLabelText(/^Narrator/)).toHaveValue("am_ryan"));
  expect(db.sent).toHaveLength(0);
});
it("shows what is different about each picture instead of the shared style",()=>{
  const style="Flat 2D cartoon illustration, thick uneven black ink outlines, stick-figure people with round heads, palette of ochre.",bare="Flat 2D cartoon illustration, thick uneven black ink outlines, simple shapes, palette of ochre.";
  const short=(prompts:string[])=>{const names=briefs(prompts.map(p=>({prompt:p})));return prompts.map(p=>names(p))};
  expect(short([style+" Wide shot. A path through golden hills.",style.replace("people","person")+" Only one character in the whole picture, drawn once. Medium shot. the character from image 1 (Round head. Red scarf) holds a fish.",bare+" Close-up. A fish tooth on sand."]))
    .toEqual(["Wide shot. A path through golden hills.","Medium shot. the character holds a fish.","Close-up. A fish tooth on sand."]);
  expect(short(["A single finished illustration in this style: Ink. The picture shows this scene: A fox sleeps. The light is soft."])).toEqual(["A fox sleeps. The light is soft."]);
  // The same picture on two models has nothing to leave out, and short own texts stay whole.
  expect(short([style+" A lamp.",style+" A lamp."])).toEqual([style+" A lamp.",style+" A lamp."]);
  // A redrawn picture is still named by its scene.
  expect(short([style+" A lamp.",style+" A lamp. Correct these problems: The lamp is missing.",style+" A door."])).toEqual(["A lamp.","A lamp.","A door."]);
  expect(short(["A fox","A fox under a lamp",""])).toEqual(["A fox","A fox under a lamp",""]);
});
it("counts only the newest review of a film as waiting",async()=>{
  const db=server([]);
  db.queue=[job({id:"b",action:"produce",status:"completed",updated:"2026-12-22 10:00:00"}),job({id:"a",action:"produce",status:"review",message:"Review script before continuing",updated:"2026-12-22 09:00:00"})];
  render(<><Rail place="queue" go={go}/><Queue go={go} tell={()=>{}}/></>);
  await screen.findByText("Finished",{selector:"h2"});
  expect(screen.queryByText("Waiting for you")).toBeNull();
  expect(screen.queryByText("Review in the film")).toBeNull();
  expect(screen.getByRole("link",{name:"Queue"})).toBeInTheDocument();
});
it("keeps the form of the Picture studio between visits",async()=>{
  server([]);
  const open=()=>render(<StrictMode><Pictures go={go} tell={()=>{}}/></StrictMode>),box=()=>screen.getByLabelText("What the picture shows");
  const first=open();
  fireEvent.change(box(),{target:{value:"A fox under a lamp"}});
  first.unmount();open();
  await waitFor(()=>expect(box()).toHaveValue("A fox under a lamp"));
});
it("repeats a result without the style, pictures and people of the form",async()=>{
  const db=server([]);db.made=[made(1,{prompt:"Ink style. A fox"})];
  sessionStorage.setItem("vf-pictures",JSON.stringify({style:"Ink style",references:[{project:pid,asset:"r.png",url:"/r.png"}],people:["x"]}));
  render(<Pictures go={go} tell={()=>{}}/>);
  fireEvent.click(await screen.findByRole("button",{name:/^Open picture/}));
  fireEvent.click(await screen.findByText("Use these settings again"));
  fireEvent.click(screen.getByRole("button",{name:"Make the picture"}));
  await waitFor(()=>expect(db.sent).toHaveLength(1));
  expect((db.sent[0].body.items as PictureSpec[])[0]).toMatchObject({prompt:"Ink style. A fox",style:"",references:[],character_ids:[]});
});
it("edits the words and numbers of every diagram the stage can draw",()=>{
  for(const kind of ["linechart","timeline","route","versus","counter"]){
    const changed=vi.fn(),value={...stage(),actors:[],props:[prop(kind)]};
    const {unmount}=render(<StageEditor value={value} change={changed} background={async()=>{}} media={k=>k}/>);
    expect(document.querySelector("legend")?.textContent).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^Text|^Names/),{target:{value:"A, B"}});
    expect(changed.mock.lastCall?.[0].props[0].text).toBe("A, B");
    if(kind!=="route"){fireEvent.change(screen.getByLabelText(/separated by commas$/,{selector:"input:not([maxlength])"}),{target:{value:"3, 9"}});expect(changed.mock.lastCall?.[0].props[0].values).toEqual([3,9])}
    unmount();
  }
});
it("saves a half typed name when a key opens another workspace",async()=>{
  const db=server([shot("one",{chapter:"Old"})]),studio=await Studio.open(pid);
  render(<Workspace studio={studio}/>);
  fireEvent.click(screen.getByRole("tab",{name:/^Script/}));
  const box=screen.getByLabelText("Chapter 1 name");
  box.focus();fireEvent.change(box,{target:{value:"New"}});
  fireEvent.keyDown(box,{key:"3",altKey:true});
  await act(async()=>{await studio.flush()});
  expect(db.cut.shots[0].chapter).toBe("New");
});
it("opens a new film even when its library characters could not be copied",async()=>{
  const db=server([]),told=vi.fn(),created=vi.fn();
  db.people=[card("Scout",{id:"1".repeat(32)})];
  const real=db.answer;db.answer=async(m,url,body)=>url.endsWith("/library")?{status:500,data:{detail:"Disk full"}}:real(m,url,body);
  render(<Wizard cancel={()=>{}} created={created} tell={told}/>);
  fireEvent.change(screen.getByLabelText("Topic or title"),{target:{value:"Fire"}});
  fireEvent.click(screen.getByRole("radio",{name:/Pick from the library/}));
  fireEvent.click(await screen.findByRole("button",{name:/Scout/}));
  fireEvent.click(screen.getByText("Create and look first"));
  await waitFor(()=>expect(created).toHaveBeenCalledTimes(1));
  expect(created.mock.lastCall?.[1]).toBe(false);
  expect(String(told.mock.lastCall?.[0])).toMatch(/Disk full/);
});

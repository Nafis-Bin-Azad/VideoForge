import {act,cleanup,fireEvent,render,screen,waitFor,within} from "@testing-library/react";
import {afterEach,beforeEach,expect,it,vi} from "vitest";
import {SearchParamsContext} from "next/dist/shared/lib/hooks-client-context.shared-runtime";
import ProductionStudio from "./page";
import Workspace from "./workspace";
import Wizard,{fromPreset,sentences} from "./wizard";
import {Studio} from "./store";
import {returned} from "./script";
import Player,{captionAt,timedWords} from "./player";
import {camera,presence} from "./frame";
import {Playhead,shotAt,startTimes} from "./sound";
import {range} from "./board";
import {person,Shot,shot} from "./studio";
import {newCut,pid,server} from "./test-server";

beforeEach(()=>{history.replaceState(null,"","/");Element.prototype.scrollIntoView=()=>{};HTMLMediaElement.prototype.pause=()=>{};HTMLMediaElement.prototype.load=()=>{}});
afterEach(()=>{cleanup();vi.unstubAllGlobals()});
async function show(shots:Shot[]){
  const db=server(shots),studio=await Studio.open(pid);
  render(<Workspace studio={studio}/>);
  return {db,studio};
}

it("keeps focus and text while a change is saved",async()=>{
  const {db}=await show([shot("one")]);
  const box=screen.getByLabelText("What the picture shows");
  box.focus();
  fireEvent.change(box,{target:{value:"a fox"}});
  await waitFor(()=>expect(db.cut.shots[0].prompt).toBe("a fox"),{timeout:2500});
  await waitFor(()=>expect(screen.getByText("Saved")).toBeInTheDocument());
  expect(document.activeElement).toBe(box);
  expect(box).toHaveValue("a fox");
});
it("selects a range and never sends paid shots in a group action",async()=>{
  const {db}=await show([shot("one"),shot("two",{provider:"higgsfield"}),shot("three",{approved:true}),shot("four")]);
  const bodies:{action:string;targets:string[]}[]=[];
  const real=fetch;
  vi.stubGlobal("fetch",(u:string,o:RequestInit)=>{if(u.endsWith("/jobs")&&o?.method==="POST")bodies.push(JSON.parse(o.body as string));if(u.endsWith("/higgsfield"))throw new Error("paid");return real(u,o)});
  fireEvent.click(screen.getByRole("button",{name:/^Shot 1\. /}));
  fireEvent.click(screen.getByRole("button",{name:/^Shot 4\. /}),{shiftKey:true});
  const bar=screen.getByRole("toolbar",{name:"Actions for selected shots"});
  expect(within(bar).getByText("4 selected")).toBeInTheDocument();
  await act(async()=>{fireEvent.click(within(bar).getByText("Draw again"))});
  await waitFor(()=>expect(bodies).toHaveLength(1));
  expect(bodies[0]).toMatchObject({action:"images",targets:[db.cut.shots[0].id,db.cut.shots[3].id]});
});
it("approves the selection",async()=>{
  const {db}=await show([shot("one"),shot("two")]);
  fireEvent.keyDown(window,{key:"a",ctrlKey:true});
  fireEvent.click(within(screen.getByRole("toolbar",{name:"Actions for selected shots"})).getByText("Approve"));
  await waitFor(()=>expect(db.cut.shots.every(s=>s.approved)).toBe(true));
});
it("shows the exact text and sends a paid request only after approval",async()=>{
  const {db}=await show([shot("one",{provider:"higgsfield",prompt:"A fox"})]);
  fireEvent.click(screen.getByText("Draw picture"));
  const dialog=await screen.findByRole("dialog",{name:"Approve one Higgsfield request"});
  expect(dialog.querySelector("pre")?.textContent).toBe("s\nA fox");
  expect(db.calls.some(c=>c.includes("higgsfield")||c==="POST /jobs")).toBe(false);
  expect(within(dialog).getByText("Approve this one request")).toBeDisabled();
});
it("creates a project from the wizard",async()=>{
  const sent:Record<string,unknown>[]=[],preset={id:"p",name:"Long explainer",description:"d",cut:{target_seconds:600,target_shots:250,style:"ink",cast:[],cast_plan:"invent"}};
  vi.stubGlobal("fetch",async(u:string,o:RequestInit={})=>{
    if(o.method==="POST"&&u.endsWith("/projects")){sent.push(JSON.parse(o.body as string));return {ok:true,json:async()=>({id:pid,revision:1,cut:{}})}}
    if(u.endsWith("/presets"))return {ok:true,json:async()=>[preset]};
    return {ok:false,status:404,statusText:"",json:async()=>({})};
  });
  const created=vi.fn();
  render(<Wizard cancel={()=>{}} tell={()=>{}} created={created}/>);
  fireEvent.click(await screen.findByRole("radio",{name:/Long explainer/}));
  expect(screen.getByLabelText(/Number of pictures/)).toHaveValue(250);
  expect(screen.getByText("about 33 min")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Topic or title"),{target:{value:"Fire"}});
  fireEvent.click(screen.getByLabelText(/Look for sources online/));
  fireEvent.click(screen.getByText("Create and start"));
  await waitFor(()=>expect(created).toHaveBeenCalledWith(expect.anything(),true));
  expect(sent[0]).toMatchObject({title:"Fire",target_shots:250,target_seconds:600,style:"ink",cast_plan:"invent"});
  expect(sent[0].cast).toEqual([]);
});
it("starts production once after Create and start",async()=>{
  const db=server([shot("one")]),real=fetch;
  vi.stubGlobal("fetch",(u:string,o:RequestInit={})=>o.method==="POST"&&u==="/api/studio/projects"?real("/api/studio/projects/"+pid):
    /presets|assistants|status$|characters/.test(u)?Promise.resolve({ok:false,status:404,statusText:"",json:async()=>({})}):real(u,o));
  history.replaceState(null,"","/studio?p=new");
  render(<ProductionStudio/>);
  fireEvent.change(await screen.findByLabelText("Topic or title"),{target:{value:"Fire"}});
  expect(screen.getByText("Create and start")).toBeDisabled();
  fireEvent.click(screen.getByLabelText(/Look for sources online/));
  fireEvent.click(screen.getByText("Create and start"));
  await screen.findByText("Full production");
  expect(location.search).toBe("?p="+pid);
  expect(db.calls.filter(c=>c==="POST /jobs")).toHaveLength(1);
});
it("reads an answer wrapped in text",()=>{
  expect(returned('Sure!\n```json\n{"shots":[{"line":"a"}],"extra":1}\n```')).toMatchObject({shots:[{line:"a"}]});
  expect(()=>returned("no json")).toThrow(/complete answer/);
});
it("gives preset cast new ids everywhere",()=>{
  const old="c".repeat(32),next=fromPreset({cast:[person("A",{id:old})],shots:[shot("x",{cast:[old]})]});
  expect(next.shots![0].cast).toEqual([next.cast![0].id]);
  expect(next.cast![0].id).not.toBe(old);
  const two=fromPreset({cast:[{name:"A"},{name:"B"}] as never}).cast!;
  expect(two[0].id).not.toBe(two[1].id);
  expect(sentences("One. Two?\nThree")).toEqual(["One.","Two?","Three"]);
});
it("times shots, camera and captions",()=>{
  const {starts,total}=startTimes([{duration:2},{duration:3},{duration:1}]);
  expect([starts,total,shotAt(starts,1.9),shotAt(starts,2),shotAt(starts,99)]).toEqual([[0,2,5],6,0,1,2]);
  expect(camera(shot("",{motion:"keyframes",zoom:1,end_zoom:2,x:0,end_x:1}),.5)).toEqual({zoom:1.5,x:.5,y:.5});
  expect(presence(shot("",{motion:"fade",duration:4}),0,24,true)).toBe(0);
  const words=timedWords(shot("Hello brave world"),[["Hello",0,.4],["brave",.5,.8],["world",1,1.5]],2);
  expect(captionAt(words,.6,40)).toEqual({text:["Hello","brave","world"],now:1});
  expect(captionAt(words,3,40).text).toEqual([]);
  expect(range(["a","b","c","d"],"c","a")).toEqual(["a","b","c"]);
});

const undo=(redo=false)=>act(async()=>{fireEvent.click(screen.getByRole("button",{name:redo?"Redo":"Undo"}))});
/** A tab may carry a count after its name. */
const tab=(name:string)=>fireEvent.click(screen.getByRole("tab",{name:new RegExp("^"+name)}));
it("undoes and redoes pasted shots",async()=>{
  const {db,studio}=await show([]);
  const saved=async(n:number)=>{await act(async()=>{await studio.flush()});expect(db.cut.shots).toHaveLength(n)};
  fireEvent.change(screen.getByLabelText("Or paste your own"),{target:{value:"One line.\nTwo lines."}});
  fireEvent.click(screen.getByText("Divide into shots"));
  await waitFor(()=>expect(studio.snapshot().cut.shots.length).toBeGreaterThan(0));
  await saved(2);await undo();await saved(0);await undo(true);await saved(2);
});
it("renames a chapter once, and not while one of its shots is approved",async()=>{
  const {db,studio}=await show([shot("one",{chapter:"Int"}),shot("two",{chapter:"Intro"}),shot("three",{chapter:"Intro"}),shot("four",{chapter:"End",approved:true}),shot("five",{chapter:"End"})]);
  tab("Script");
  const box=screen.getByLabelText("Chapter 2 name");
  box.focus();
  for(const value of ["Intr","Int","Intermission"])fireEvent.change(box,{target:{value}});
  expect(studio.snapshot().cut.shots[1].chapter).toBe("Intro");
  fireEvent.keyDown(box,{key:"Enter"});
  await act(async()=>{await studio.flush()});
  expect(db.cut.shots.map(s=>s.chapter)).toEqual(["Int","Intermission","Intermission","End","End"]);
  fireEvent.focus(box);fireEvent.change(box,{target:{value:"No"}});fireEvent.keyDown(box,{key:"Escape"});fireEvent.blur(box);
  expect(studio.snapshot().cut.shots[1].chapter).toBe("Intermission");
  expect(screen.getByLabelText("Chapter 3 name")).toBeDisabled();
});
it("offers a late suggestion only on the shot it was asked for",async()=>{
  const {db,studio}=await show([shot("first"),shot("second")]);
  let answer:(p:Partial<Shot>)=>void=()=>{};
  db.idea=()=>new Promise(r=>{answer=r});
  const more=()=>{const d=screen.getByText("More").closest("details")!;d.open=true;fireEvent(d,new Event("toggle"))};
  more();
  fireEvent.change(screen.getByLabelText("Ask for other changes to this shot"),{target:{value:"Shorter"}});
  fireEvent.click(screen.getByText("Suggest changes"));
  await waitFor(()=>expect(db.calls.some(c=>c.includes("suggest"))).toBe(true));
  fireEvent.click(screen.getByRole("button",{name:/^Shot 2\. /}));more();
  await act(async()=>{answer({line:"FIRST SHORT"});await new Promise(r=>setTimeout(r,20))});
  expect(screen.getByText("Suggest changes")).toBeInTheDocument();
  expect(screen.queryByText("Use these")).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:/^Shot 1\. /}));more();
  fireEvent.click(screen.getByText("Use these"));
  expect(studio.snapshot().cut.shots.map(s=>s.line)).toEqual(["FIRST SHORT","second"]);
});
it("starts again when Play is pressed at the end",async()=>{
  vi.stubGlobal("requestAnimationFrame",(f:FrameRequestCallback)=>setTimeout(()=>f(performance.now()),16));
  vi.stubGlobal("cancelAnimationFrame",clearTimeout);
  const cut=newCut([shot("",{duration:2})]),head=new Playhead();
  render(<Player cut={cut} starts={[0]} total={2} head={head} media={k=>"/api/studio/projects/x/media/"+k} place={()=>{}}/>);
  act(()=>head.seek(1.99));
  fireEvent.click(screen.getByRole("button",{name:"Play"}));
  await act(()=>new Promise<void>(r=>setTimeout(r,60)));
  expect(head.playing).toBe(true);expect(head.t).toBeLessThan(1);
  act(()=>head.pause());
});
it("opens an earlier film from History",async()=>{
  const db=server([shot("one")]);
  db.job={id:"j",project:pid,revision:1,action:"export",target:"",status:"completed",progress:100,message:"Complete",result:"f".repeat(32),created:"2026-01-01 00:00:00",updated:"2026-01-01 00:00:00",payload:""};
  render(<Workspace studio={await Studio.open(pid)}/>);
  tab("History");
  fireEvent.click(await screen.findByText("Watch"));
  expect(screen.getByRole("tab",{name:"Timeline"})).toHaveAttribute("aria-selected","true");
  expect(screen.getByRole("button",{name:"Rendered film"})).toHaveAttribute("aria-pressed","true");
});
it("leaves Ctrl+Z to the browser in boxes that are not part of the film",async()=>{
  const {studio}=await show([shot("one",{visual:"v.png"})]);
  fireEvent.change(screen.getByLabelText("What the picture shows"),{target:{value:"important"}});
  expect(fireEvent.keyDown(screen.getByLabelText("Change this picture"),{key:"z",ctrlKey:true})).toBe(true);
  expect(studio.snapshot().cut.shots[0].prompt).toBe("important");
  expect(fireEvent.keyDown(screen.getByLabelText("What the picture shows"),{key:"z",ctrlKey:true})).toBe(false);
  expect(studio.snapshot().cut.shots[0].prompt).toBe("");
});
it("divides the words of a split shot by when they are spoken",async()=>{
  const db=server([shot("One, two three four five six",{duration:3.5,pause:1.5,audio:"split.wav"})]);
  db.receipt={words:[["One",0,.35],["two",.35,.6],["three",.6,.8],["four",.8,1],["five",1,1.2],["six",1.6,1.9]]};
  const studio=await Studio.open(pid);
  render(<Workspace studio={studio}/>);
  tab("Timeline");
  fireEvent.change(screen.getByLabelText("Position in the film"),{target:{value:"1.6"}});
  // Pressing twice while the word times load still splits once.
  fireEvent.keyDown(window,{key:"s"});fireEvent.keyDown(window,{key:"s"});
  await waitFor(()=>expect(studio.snapshot().cut.shots.length).toBeGreaterThan(1));
  await act(async()=>{await studio.flush()});
  expect(db.cut.shots.map(s=>[s.line,s.duration])).toEqual([["One, two three four five",1.6],["six",1.9]]);
});
it("previews the current shot with its neighbours",async()=>{
  const full={visual:"v.png",audio:"a.wav"};
  const {db}=await show([shot("one",full),shot("two",{...full,approved:true}),shot("three",full),shot("four",full),shot("five")]);
  const button=()=>screen.getByText("Preview this part");
  tab("Storyboard");
  fireEvent.click(screen.getByRole("button",{name:/^Shot 4\. /}));
  expect(button()).toBeDisabled();
  fireEvent.click(screen.getByRole("button",{name:/^Shot 2\. /}));
  await act(async()=>{fireEvent.click(button())});
  await waitFor(()=>expect(db.bodies).toHaveLength(1));
  expect(db.bodies[0]).toMatchObject({action:"preview",targets:db.cut.shots.slice(0,3).map(s=>s.id)});
});
it("offers every production step on its own",async()=>{
  await show([shot("one")]);
  const stages=screen.getByRole("toolbar",{name:"Production steps",hidden:true});
  for(const name of ["Find sources","Write script","Plan pictures","Design characters","Record voice","Draw pictures","Check pictures","Make AI clips","Preview film","Export film"])
    expect(within(stages).getByText(name)).toBeInTheDocument();
});
it("returns to the film list when a menu link changes the address",async()=>{
  server([shot("one")]);
  history.replaceState(null,"","/studio?p="+pid);
  const at=(q:string)=><SearchParamsContext.Provider value={new URLSearchParams(q)}><ProductionStudio/></SearchParamsContext.Provider>;
  const {rerender}=render(at("p="+pid));
  await screen.findByRole("tab",{name:/^Research/});
  history.replaceState(null,"","/studio");
  rerender(at(""));
  await waitFor(()=>expect(screen.queryByRole("tab",{name:/^Research/})).toBeNull());
});

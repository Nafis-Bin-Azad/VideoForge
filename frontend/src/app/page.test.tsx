import {expect,it,vi} from "vitest";

const redirect=vi.hoisted(()=>vi.fn());
vi.mock("next/navigation",()=>({redirect}));

import Home from "./page";

it("opens the studio as the home page",()=>{
  Home();
  expect(redirect).toHaveBeenCalledWith("/studio");
});

import React,{useState} from "react";
import {definePlugin} from "@kollab/plugin";
const h=React.createElement;
function View({workspaceRead}) {
  const [marker,setMarker]=useState("");
  return h("div",null,h("button",{disabled:!workspaceRead,onClick:async()=>setMarker((await workspaceRead("workspace")).marker)},"Read fixture book"),h("p",null,marker));
}
export default definePlugin(k=>{k.menu("fixture-page");k.page({id:"fixture-page",title:"ManuCraft",tabs:[{id:"global",label:"Global",render:View}]});k.view({id:"book-workspace",label:"ManuCraft",needs_folder:true,render:View});});

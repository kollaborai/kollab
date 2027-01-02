import { afterEach, describe, expect, it } from "vitest";
import {clearDraftOwner,reportDraftDirty,requestDraftLeave,resolveDraftLeave,withDraftLeave} from "./draft-leave";

describe("host draft navigation scope",() => {
  const one=Symbol("one"), two=Symbol("two");
  afterEach(()=>{clearDraftOwner(one);clearDraftOwner(two);resolveDraftLeave(false);});
  it("requires valid current scope and only one owner; stale registrations cannot block other views",async()=>{
    let valid=true;
    expect(reportDraftDirty(one,true,()=>valid)).toBe(true);
    expect(reportDraftDirty(two,true,()=>true)).toBe(false);
    valid=false;
    expect(reportDraftDirty(one,true,()=>valid)).toBe(false);
    expect(requestDraftLeave()).toBe(true);
    expect(reportDraftDirty(two,true,()=>true)).toBe(true);
    const pending=requestDraftLeave();
    resolveDraftLeave(true);
    expect(await pending).toBe(true);
  });
  it("keeps editing or discards with a human decision, and rejects concurrent navigation",async()=>{
    expect(reportDraftDirty(one,true,()=>true)).toBe(true);
    let calls=0;
    withDraftLeave(()=>calls++);
    expect(requestDraftLeave()).toBe(false);
    resolveDraftLeave(false);
    await Promise.resolve();
    expect(calls).toBe(0);
    withDraftLeave(()=>calls++);
    resolveDraftLeave(true);
    await Promise.resolve();
    expect(calls).toBe(1);
  });
  it("unmount/revoke clears pending without allowing stale owner to affect new view",async()=>{
    reportDraftDirty(one,true,()=>true);
    const pending=requestDraftLeave();
    clearDraftOwner(one);
    expect(await pending).toBe(false);
    expect(requestDraftLeave()).toBe(true);
    reportDraftDirty(two,true,()=>true);
    clearDraftOwner(one);
    const next=requestDraftLeave();
    resolveDraftLeave(false);
    expect(await next).toBe(false);
  });
});

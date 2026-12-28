import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import type { Me } from "./types";
import { showOrganisation } from "./client";

const me = (tenant_id: string) => ({ tenant_id }) as Me;

describe("showOrganisation", () => {
  it("makes what is on screen reload for the new organisation", async () => {
    const client = new QueryClient();
    let tenant = "a";
    // The sidebar's list stays on screen while the organisation changes.
    const list = new QueryObserver(client, { queryKey: ["conversations", "page", 1], queryFn: async () => [`of ${tenant}`] });
    const seen: unknown[] = [];
    const unsubscribe = list.subscribe((r) => r.data && seen.push(r.data));
    await client.refetchQueries();
    expect(list.getCurrentResult().data).toEqual(["of a"]);

    tenant = "b";
    await showOrganisation(client, me("b"));

    expect(list.getCurrentResult().data).toEqual(["of b"]);
    expect(client.getQueryData(["me"])).toEqual(me("b"));
    unsubscribe();
  });
});

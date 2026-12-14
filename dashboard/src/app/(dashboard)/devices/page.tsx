import { redirect } from "next/navigation";

import { Pager } from "@/components/data-table/pager";
import { DeviceManager } from "@/components/device-manager";
import { somnia, unwrap } from "@/lib/api/client";
import { clampPage, keepParams, readPaging, type Search } from "@/lib/paging";

export const dynamic = "force-dynamic";

export default async function DevicesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const params = await searchParams;
  const paging = readPaging(params);
  const api = await somnia();
  const devices = unwrap(
    await api.GET("/v1/devices", { params: { query: { limit: paging.size, offset: paging.offset } } }),
  );
  const shown = clampPage(paging, devices.total);
  if (shown.page !== paging.page) {
    const last = new URLSearchParams(keepParams(params, ["page"]));
    if (shown.page > 1) last.set("page", String(shown.page));
    redirect(last.size ? "/devices?" + last.toString() : "/devices");
  }

  return (
    <section className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">Devices</h1>
        <p className="text-sm text-muted-foreground">
          Each coding agent gets its own token. Revoking a token immediately blocks that device.
        </p>
      </div>
      <DeviceManager devices={devices.items} />
      <Pager path="/devices" params={keepParams(params)} page={shown.page} size={shown.size} total={devices.total} />
    </section>
  );
}

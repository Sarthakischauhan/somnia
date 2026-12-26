import Link from "next/link";

import { MemoryStatusBadge } from "@/components/memory-badges";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { LinkedMemory } from "@/lib/memory-links";
import { linkLabel } from "@/lib/memory-links";
import { shortId } from "@/lib/format";

function LinkList({ items, empty }: { items: LinkedMemory[]; empty: string }) {
  if (items.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="space-y-2">
      {items.map((link) => (
        <li key={link.conflictId} className="rounded-md border p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Link href={`/memories/${link.memory.id}`} className="font-mono hover:underline">
              {shortId(link.memory.id)}
            </Link>
            <Badge variant="outline">{linkLabel(link)}</Badge>
            <MemoryStatusBadge memory={link.memory} />
          </div>
          <p className="mt-1">{link.memory.content}</p>
          {link.rationale && <p className="mt-1 text-xs text-muted-foreground">{link.rationale}</p>}
        </li>
      ))}
    </ul>
  );
}

export function LinkedMemories({ linked, disputes }: { linked: LinkedMemory[]; disputes: LinkedMemory[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Linked memories</CardTitle>
        <CardDescription>
          Memories kept alongside this one because both hold in different contexts, and disputes that name it.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 md:grid-cols-2">
        <div className="space-y-2">
          <h3 className="text-sm font-medium">Coexists with</h3>
          <LinkList items={linked} empty="No coexist links." />
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-medium">Conflict context</h3>
          <LinkList items={disputes} empty="No disputes." />
        </div>
      </CardContent>
    </Card>
  );
}

import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { SimilarMemory } from "@/lib/api/types";
import { mergeMemories } from "@/lib/curation-actions";
import { shortId } from "@/lib/format";

async function mergeInto(keepId: string, mergeId: string) {
  "use server";
  await mergeMemories(keepId, [mergeId], null);
}

export function SimilarMemories({ memoryId, items }: { memoryId: string; items: SimilarMemory[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Similar memories</CardTitle>
        <CardDescription>
          Active memories closest to this one by embedding. Merging folds one into this memory: it is superseded,
          and its sessions and use count move here.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">No similar active memories.</p>
        ) : (
          <ul className="space-y-2">
            {items.map(({ memory, similarity }) => (
              <li key={memory.id} className="flex items-start justify-between gap-3 rounded-md border p-3 text-sm">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Link href={`/memories/${memory.id}`} className="font-mono hover:underline">
                      {shortId(memory.id)}
                    </Link>
                    <span>{memory.type}</span>
                    <span className="tabular-nums">similarity {similarity.toFixed(2)}</span>
                  </div>
                  <p>{memory.content}</p>
                </div>
                <form action={mergeInto.bind(null, memoryId, memory.id)}>
                  <Button type="submit" size="sm" variant="outline">
                    Merge here
                  </Button>
                </form>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

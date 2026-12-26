import { FileCode, GitCommitHorizontal } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { Memory } from "@/lib/api/types";
import { expiryState, fileName, shortCommit } from "@/lib/memory-provenance";
import { formatDateTime } from "@/lib/format";

const MAX_FILES = 3;

export function ProvenanceChips({ memory, now }: { memory: Memory; now?: Date }) {
  const expiry = expiryState(memory.valid_until, now);
  const files = memory.file_paths;
  if (files.length === 0 && !memory.git_commit && expiry === "none" && !memory.stale_at) return null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {files.slice(0, MAX_FILES).map((path) => (
        <Badge key={path} variant="outline" className="font-mono text-xs font-normal" title={path}>
          <FileCode /> {fileName(path)}
        </Badge>
      ))}
      {files.length > MAX_FILES && (
        <Badge variant="outline" className="text-xs font-normal" title={files.slice(MAX_FILES).join("\n")}>
          +{files.length - MAX_FILES}
        </Badge>
      )}
      {memory.git_commit && (
        <Badge variant="outline" className="font-mono text-xs font-normal" title={memory.git_commit}>
          <GitCommitHorizontal /> {shortCommit(memory.git_commit)}
        </Badge>
      )}
      {expiry !== "none" && (
        <Badge variant={expiry === "expired" ? "destructive" : "secondary"} className="text-xs font-normal">
          {expiry === "expired" ? "expired" : "expires"} {formatDateTime(memory.valid_until)}
        </Badge>
      )}
      {memory.stale_at && (
        <Badge variant="destructive" className="text-xs font-normal" title={memory.stale_reason ?? undefined}>
          stale
        </Badge>
      )}
    </div>
  );
}

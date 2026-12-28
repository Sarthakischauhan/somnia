import { notFound } from "next/navigation";

import { PullView } from "@/components/reviews/pull-view";

const SEGMENT = /^[\w.-]+$/;
const PR_NUMBER = /^[1-9]\d{0,8}$/;

export default async function PullOverviewPage({
  params,
}: {
  params: Promise<{ owner: string; repo: string; number: string }>;
}) {
  const { owner, repo, number } = await params;
  if (!SEGMENT.test(owner) || !SEGMENT.test(repo) || !PR_NUMBER.test(number)) {
    notFound();
  }
  return <PullView repo={`${owner}/${repo}`} number={Number(number)} tab="overview" />;
}

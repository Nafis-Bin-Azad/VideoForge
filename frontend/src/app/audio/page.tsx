"use client";

import Link from "next/link";

import { PageHeader } from "@/components/shared";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function AudioPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Audio"
        description="Audio is now generated natively inside Wan2GP LTX clips, so VideoForge no longer uses a separate manual audio studio for scene work."
      />

      <Card>
        <CardHeader>
          <CardTitle>Integrated Audio Flow</CardTitle>
          <CardDescription>
            Scene planning, subtitles, and final muxing stay in the main Create Scene pipeline.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-sm text-muted-foreground">
          <p>
            Start a scene from the main generator and include dialogue, ambience, and music direction in the video prompt. Wan2GP handles native clip audio there.
          </p>
          <Link href="/create-scene">
            <Button>Create a Scene</Button>
          </Link>
        </CardContent>
      </Card>
    </div>
  );
}

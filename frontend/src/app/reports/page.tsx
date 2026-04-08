"use client";

import { Calendar, Download, FileText } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { toast } from "sonner";
import { format } from "date-fns";

import { escapeHtml, FormattedReport } from "@/components/reports/formatted-report";
import { JsonViewer, PageHeader } from "@/components/shared";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";

const REPORT_TYPES = [
  { value: "morning", label: "Morning" },
  { value: "research", label: "Research" },
  { value: "render_failure", label: "Render Failure" },
  { value: "lora_training", label: "LoRA Training" },
] as const;

type ReportTypeValue = (typeof REPORT_TYPES)[number]["value"];

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export default function ReportsPage() {
  const [reportType, setReportType] = useState<ReportTypeValue>("morning");
  const [date, setDate] = useState(format(new Date(), "yyyy-MM-dd"));
  const [loading, setLoading] = useState(false);
  const [merged, setMerged] = useState<Record<string, unknown> | null>(null);
  const [tab, setTab] = useState("formatted");

  const jsonBody = useMemo(() => {
    if (!merged) return null;
    const { _markdown: _m, _html: _h, ...rest } = merged;
    return rest;
  }, [merged]);

  const markdownText = useMemo(() => {
    if (!merged) return "";
    if (typeof merged._markdown === "string") return merged._markdown;
    return JSON.stringify(jsonBody, null, 2);
  }, [merged, jsonBody]);

  const htmlText = useMemo(() => {
    if (!merged) return "";
    return typeof merged._html === "string" ? merged._html : "";
  }, [merged]);

  const generate = async () => {
    setLoading(true);
    try {
      const base = {
        report_type: reportType,
        date: reportType === "morning" ? date : undefined,
      };
      const [jsonR, mdR, htmlR] = await Promise.all([
        api.reports.generate({ ...base, format: "json" }),
        api.reports.generate({ ...base, format: "markdown" }),
        api.reports.generate({ ...base, format: "html" }),
      ]);
      const j = jsonR as Record<string, unknown>;
      const m = mdR as Record<string, unknown>;
      const h = htmlR as Record<string, unknown>;
      setMerged({
        ...j,
        _markdown:
          typeof m._markdown === "string" ? m._markdown : undefined,
        _html: typeof h._html === "string" ? h._html : undefined,
      });
      setTab("formatted");
      toast.success("Report generated");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Report failed");
    } finally {
      setLoading(false);
    }
  };

  const exportJson = useCallback(() => {
    if (!jsonBody) return;
    downloadBlob(
      JSON.stringify(jsonBody, null, 2),
      `report-${reportType}.json`,
      "application/json"
    );
    toast.success("JSON exported");
  }, [jsonBody, reportType]);

  const exportMd = useCallback(() => {
    downloadBlob(markdownText, `report-${reportType}.md`, "text/markdown");
    toast.success("Markdown exported");
  }, [markdownText, reportType]);

  const exportHtml = useCallback(() => {
    const body = htmlText || `<pre>${escapeHtml(markdownText)}</pre>`;
    downloadBlob(body, `report-${reportType}.html`, "text/html");
    toast.success("HTML exported");
  }, [htmlText, markdownText, reportType]);

  const todayMorning = format(new Date(), "yyyy-MM-dd");

  return (
    <div className="space-y-8">
      <PageHeader
        title="Reports"
        description="Generate morning digests, research summaries, and pipeline audits."
      />

      <Card className="border-border/80 bg-card/50">
        <CardHeader>
          <CardTitle className="text-base">Generate</CardTitle>
          <CardDescription>
            Runs three backend formats in parallel for the viewer tabs and exports.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end">
          <div className="space-y-2">
            <Label>Report type</Label>
            <Select
              value={reportType}
              onValueChange={(v) => setReportType(v as ReportTypeValue)}
            >
              <SelectTrigger className="w-[220px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {REPORT_TYPES.map((r) => (
                  <SelectItem key={r.value} value={r.value}>
                    {r.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {reportType === "morning" ? (
            <div className="space-y-2">
              <Label htmlFor="rep-date">Date</Label>
              <Input
                id="rep-date"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                className="w-[180px]"
              />
            </div>
          ) : null}
          <Button type="button" onClick={generate} disabled={loading}>
            {loading ? "Generating…" : "Generate Report"}
          </Button>
          <Button
            type="button"
            variant="secondary"
            onClick={async () => {
              try {
                const r = await api.reports.morning(todayMorning);
                setMerged(r as Record<string, unknown>);
                setReportType("morning");
                setDate(todayMorning);
                setTab("formatted");
                toast.success("Loaded morning report");
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "Failed");
              }
            }}
          >
            <Calendar className="mr-2 size-4" />
            View Today&apos;s Morning Report
          </Button>
        </CardContent>
      </Card>

      <Card className="border-border/80 bg-card/50">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-4 space-y-0">
          <div>
            <CardTitle className="text-base">Report viewer</CardTitle>
            <CardDescription>Formatted overview plus raw exports.</CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={exportJson} disabled={!merged}>
              <Download className="mr-1 size-4" />
              JSON
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={exportMd} disabled={!merged}>
              <FileText className="mr-1 size-4" />
              Markdown
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={exportHtml} disabled={!merged}>
              <Download className="mr-1 size-4" />
              HTML
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {!merged ? (
            <p className="text-sm text-muted-foreground">
              Generate a report to see formatted data and exports.
            </p>
          ) : (
            <Tabs value={tab} onValueChange={setTab} className="space-y-4">
              <TabsList>
                <TabsTrigger value="formatted">Formatted</TabsTrigger>
                <TabsTrigger value="json">JSON</TabsTrigger>
                <TabsTrigger value="markdown">Markdown</TabsTrigger>
                <TabsTrigger value="html">HTML</TabsTrigger>
              </TabsList>
              <TabsContent value="formatted">
                <FormattedReport data={merged} />
              </TabsContent>
              <TabsContent value="json">
                <JsonViewer data={jsonBody} title="Report JSON" defaultExpanded />
              </TabsContent>
              <TabsContent value="markdown">
                <pre className="max-h-[min(70vh,420px)] overflow-auto rounded-lg border border-border/60 bg-muted/20 p-4 font-mono text-xs leading-relaxed">
                  {markdownText}
                </pre>
              </TabsContent>
              <TabsContent value="html">
                {htmlText ? (
                  <div
                    className="report-html-preview max-h-[min(70vh,420px)] overflow-auto rounded-lg border border-border/60 bg-background p-4"
                    dangerouslySetInnerHTML={{ __html: htmlText }}
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">No HTML payload returned.</p>
                )}
              </TabsContent>
            </Tabs>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

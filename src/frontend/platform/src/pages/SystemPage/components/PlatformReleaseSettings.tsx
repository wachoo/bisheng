import { Button, Input, Switch, Textarea, toast } from "@bisheng/ui";
import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import {
  getPlatformReleaseNote,
  savePlatformReleaseNote,
  type PlatformReleaseNote,
} from "@/controllers/API/platformReleaseNote";
import { showApiError } from "@/controllers/request";

export function PlatformReleaseSettings() {
  const { t } = useTranslation();
  const { reloadConfig } = useContext(locationContext);
  const [details, setDetails] = useState<PlatformReleaseNote>();
  const [version, setVersion] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [published, setPublished] = useState(false);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  const apply = (result: PlatformReleaseNote) => {
    setDetails(result);
    setVersion(result.version);
    setTitle(result.title);
    setContent(result.content);
    setPublished(result.published);
  };

  useEffect(() => {
    let active = true;
    getPlatformReleaseNote()
      .then((result) => {
        if (!active) return;
        apply(result);
        setFailed(false);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [retry]);

  const handleSave = async () => {
    if (!details || saving) return;
    if (!version.trim()) {
      toast.show({ type: "error", message: t("releaseNote.versionRequired") });
      return;
    }
    if (published && !content.trim()) {
      toast.show({ type: "error", message: t("releaseNote.contentRequired") });
      return;
    }
    setSaving(true);
    try {
      const result = await savePlatformReleaseNote({
        version: version.trim(),
        title: title.trim(),
        content,
        published,
      });
      apply(result);
      setFailed(false);
      toast.show({ type: "success", message: t("releaseNote.saved") });
      reloadConfig();
    } catch (error) {
      showApiError(error);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="mb-5 shrink-0">
      <h2 className="mb-1 font-bold">{t("releaseNote.title")}</h2>
      <p className="mb-3 text-xs text-muted-foreground">{t("releaseNote.description")}</p>
      {failed && (
        <div role="alert" className="mb-2 flex items-center gap-2">
          {t("releaseNote.unavailable")}
          <Button size="small" variant="outlined" onClick={() => setRetry((value) => value + 1)}>
            {t("releaseNote.retry")}
          </Button>
        </div>
      )}
      {details && (
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">{t("releaseNote.version")}</span>
            <Input
              aria-label={t("releaseNote.version")}
              value={version}
              maxLength={64}
              placeholder={details.current_version || ""}
              onChange={(event) => setVersion(event.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">{t("releaseNote.titleField")}</span>
            <Input
              aria-label={t("releaseNote.titleField")}
              value={title}
              maxLength={120}
              placeholder={t("releaseNote.titlePlaceholder")}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">{t("releaseNote.content")}</span>
            <Textarea
              aria-label={t("releaseNote.content")}
              value={content}
              rows={6}
              maxLength={20000}
              showCount
              placeholder={t("releaseNote.contentPlaceholder")}
              onChange={(event) => setContent(event.target.value)}
            />
          </label>
          <div className="flex items-center justify-between gap-4 border-b border-border py-2">
            <div>
              <div id="release-note-publish-label" className="text-sm font-medium">
                {t("releaseNote.publishNotice")}
              </div>
              <p id="release-note-publish-hint" className="text-xs text-muted-foreground">
                {details.published && details.published_at
                  ? t("releaseNote.publishedAt", { time: details.published_at })
                  : t("releaseNote.draftHint")}
              </p>
            </div>
            <Switch
              aria-labelledby="release-note-publish-label"
              aria-describedby="release-note-publish-hint"
              checked={published}
              disabled={saving}
              onCheckedChange={setPublished}
            />
          </div>
          <div>
            <Button loading={saving} onClick={() => void handleSave()}>
              {published ? t("releaseNote.saveAndPublish") : t("releaseNote.saveDraft")}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

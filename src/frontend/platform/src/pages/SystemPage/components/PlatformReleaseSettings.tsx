import { Button, Input, Select, Textarea, toast } from "@bisheng/ui";
import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import {
  getPlatformReleaseNote,
  savePlatformReleaseNote,
  type PlatformReleaseNote,
  type PlatformReleaseNoteEntry,
} from "@/controllers/API/platformReleaseNote";
import { showApiError } from "@/controllers/request";

export function PlatformReleaseSettings() {
  const { t } = useTranslation();
  const { reloadConfig } = useContext(locationContext);
  const [details, setDetails] = useState<PlatformReleaseNote>();
  const [selectedVersion, setSelectedVersion] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [version, setVersion] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  const loadEntry = (entry: PlatformReleaseNoteEntry) => {
    setSelectedVersion(entry.version);
    setVersion(entry.version);
    setTitle(entry.title);
    setContent(entry.content);
    setCreating(false);
  };

  const startNew = (result: PlatformReleaseNote) => {
    setSelectedVersion(null);
    setVersion(result.current_version ?? "");
    setTitle("");
    setContent("");
    setCreating(true);
  };

  const apply = (result: PlatformReleaseNote, preferred?: string) => {
    setDetails(result);
    const target = preferred ?? result.active_version ?? result.notes[0]?.version;
    const entry = target ? result.notes.find((note) => note.version === target) : undefined;
    if (entry) {
      loadEntry(entry);
    } else {
      startNew(result);
    }
  };

  useEffect(() => {
    let active = true;
    getPlatformReleaseNote()
      .then((result) => {
        if (!active) return;
        setDetails(result);
        const target = result.active_version ?? result.notes[0]?.version;
        const entry = target ? result.notes.find((note) => note.version === target) : undefined;
        if (entry) {
          setSelectedVersion(entry.version);
          setVersion(entry.version);
          setTitle(entry.title);
          setContent(entry.content);
          setCreating(false);
        } else {
          setSelectedVersion(null);
          setVersion(result.current_version ?? "");
          setTitle("");
          setContent("");
          setCreating(true);
        }
        setFailed(false);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [retry]);

  const handleSave = async (publish: boolean) => {
    if (!details || saving) return;
    if (!version.trim()) {
      toast.show({ type: "error", message: t("releaseNote.versionRequired") });
      return;
    }
    if (publish && !content.trim()) {
      toast.show({ type: "error", message: t("releaseNote.contentRequired") });
      return;
    }
    setSaving(true);
    try {
      const result = await savePlatformReleaseNote({
        version: version.trim(),
        title: title.trim(),
        content,
        published: publish,
      });
      apply(result, version.trim());
      setFailed(false);
      toast.show({
        type: "success",
        message: publish ? t("releaseNote.published", { version: version.trim() }) : t("releaseNote.saved"),
      });
      reloadConfig();
    } catch (error) {
      showApiError(error);
    } finally {
      setSaving(false);
    }
  };

  const selectedNote = creating
    ? undefined
    : details?.notes.find((note) => note.version === selectedVersion);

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
          <div className="flex flex-wrap items-center gap-2">
            {details.notes.length > 0 && (
              <Select
                aria-label={t("releaseNote.selectVersion")}
                className="w-64"
                value={creating ? null : selectedVersion}
                placeholder={t("releaseNote.newVersion")}
                options={details.notes.map((note) => ({
                  value: note.version,
                  label: note.active
                    ? `${note.version} · ${t("releaseNote.activeBadge")}`
                    : note.version,
                  description: t("releaseNote.updatedAt", { time: note.updated_at }),
                }))}
                onChange={(value) => {
                  const entry = details.notes.find((note) => note.version === String(value));
                  if (entry) loadEntry(entry);
                }}
              />
            )}
            <Button size="small" variant="outlined" disabled={saving} onClick={() => startNew(details)}>
              {t("releaseNote.newVersion")}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            {details.active_version && details.published_at
              ? t("releaseNote.activeVersion", {
                  version: details.active_version,
                  time: details.published_at,
                })
              : t("releaseNote.noActiveVersion")}
          </p>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">{t("releaseNote.version")}</span>
            <Input
              aria-label={t("releaseNote.version")}
              value={version}
              readOnly={!creating}
              className={!creating ? "bg-muted" : undefined}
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
          {selectedNote?.pending && (
            <p className="text-xs text-muted-foreground">{t("releaseNote.pendingHint")}</p>
          )}
          <div className="flex items-center gap-2">
            <Button variant="outlined" loading={saving} onClick={() => void handleSave(false)}>
              {t("releaseNote.saveDraft")}
            </Button>
            <Button loading={saving} onClick={() => void handleSave(true)}>
              {t("releaseNote.saveAndPublish")}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  api,
  type Connection,
  type ModelInfo,
  type ModelSettings,
} from "../api";
import { errorText, LANGS, useI18n, type Lang, type MessageKey } from "../i18n";
import { askDelete } from "../dialogs";
import PageClose from "../components/PageClose";
import Modal, { ModalActions } from "../components/Modal";
import { setShowPrompt } from "../showPrompt";
import { StyleSettings } from "./Style";
import { ModelSelect } from "../components/ModelSelect";

// The sections of Settings, in their order. "Style" belongs to a project and shows only
// when Settings are opened from one (owner's notes 28.11, items 54 and 57).
// "Images" holds the style too (owner's notes 30.11, item 116).
const TABS = ["general", "images", "connections"] as const;
type Tab = (typeof TABS)[number];

// Each language by its own name, so the reader finds theirs whatever is chosen now.
const LANG_NAMES: Record<Lang, string> = {
  ru: "Русский",
  by: "Беларуская",
  en: "English",
};

// Ready services fill in their address; "Own address" asks for it (owner's notes 30.11, item 129).
const SERVICES = [
  { id: "hubris", name: "Hubris", url: "https://api.hubris.pw/v1" },
  { id: "openrouter", name: "OpenRouter", url: "https://openrouter.ai/api/v1" },
  { id: "own", name: "", url: "" },
] as const;
type ServiceId = (typeof SERVICES)[number]["id"];

export default function Settings() {
  const { t, lang, setLang } = useI18n();
  const [connections, setConnections] = useState<Connection[]>([]);
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [error, setError] = useState("");
  const [accounts, setAccounts] = useState(false);
  // Counts the choices of a language: "Saved" shows after each and goes away by itself (LOR-85).
  const [langSaved, setLangSaved] = useState(0);
  useEffect(() => {
    if (!langSaved) return;
    const timer = setTimeout(() => setLangSaved(0), 3000);
    return () => clearTimeout(timer);
  }, [langSaved]);
  const [isAdmin, setIsAdmin] = useState(false);
  // Opened from inside a project (the account menu adds ?project=<id>).
  const [params, setParams] = useSearchParams();
  const projectId = params.get("project");
  // Two tabs: the general ones (name, language, password) and the connections with models.
  // The old "style" tab is now part of "Images".
  const askedRaw = params.get("tab");
  const asked = (askedRaw === "style" ? "images" : askedRaw) as Tab | null;
  const tabs = [...TABS];
  const tab: Tab = asked && tabs.includes(asked) ? asked : "general";
  const setTab = (name: Tab) => {
    const next = new URLSearchParams(params);
    next.set("tab", name);
    // The top of the page before the other tab shows, so it never lands half-scrolled and
    // then jumps (owner's notes 28.11, item 55).
    window.scrollTo(0, 0);
    setParams(next, { replace: true });
  };

  const fail = useCallback((e: unknown) => setError(errorText(t, e)), [t]);
  const loadConnections = useCallback(
    () => api.connections().then(setConnections, fail),
    [fail],
  );
  useEffect(() => {
    loadConnections();
    api.settings().then(setSettings, fail);
    api.session().then((info) => {
      setAccounts(info.accounts);
      setIsAdmin(info.is_admin);
    }, fail);
  }, [loadConnections, fail]);

  const save = (patch: Partial<ModelSettings>) => {
    if (!settings) return;
    const next = { ...settings, ...patch };
    setSettings(next);
    api.saveSettings(next).catch(fail);
  };
  const remove = async (connection: Connection) => {
    if (
      !(await askDelete(
        t("settings.delete.confirm", { name: connection.name }),
      ))
    )
      return;
    await api.deleteConnection(connection.id).catch(fail);
    loadConnections();
    api.settings().then(setSettings, fail);
  };

  return (
    <main className="page narrow stack">
      <div className="row">
        <h1 className="grow">{t("settings.title")}</h1>
        <PageClose fallback={projectId ? `/projects/${projectId}` : "/"} />
      </div>
      <div className="segmented settings-tabs" role="tablist">
        {tabs.map((name) => (
          <button
            key={name}
            role="tab"
            aria-selected={tab === name}
            className={tab === name ? "active" : ""}
            onClick={() => setTab(name)}
          >
            {t(`settings.tab.${name}`)}
          </button>
        ))}
      </div>
      {error && <p className="error">{error}</p>}

      {/* Every tab stays mounted and only the hidden one is out of sight: switching back does
          not load the project name and the models again, so nothing grows after it shows
          (owner's notes 28.11, item 55). */}
      <div className="stack settings-tab" hidden={tab !== "general"}>
        {projectId && <ProjectTitle projectId={projectId} onError={fail} />}

        <section className="panel pad row lang-row">
          {/* Also in English: whoever landed in a language they cannot read finds it (LOR-46). */}
          <h2 className="grow">
            {t("settings.language")}
            {lang !== "en" && <span lang="en"> / Language</span>}
          </h2>
          <span className="muted small" role="status">
            {langSaved > 0 && t("app.saved")}
          </span>
          <select
            className="input lang-select"
            value={lang}
            onChange={(e) => {
              setLang(e.target.value as Lang);
              setLangSaved((n) => n + 1);
            }}
            aria-label={t("settings.language")}
          >
            {LANGS.map((code) => (
              <option key={code} value={code}>
                {LANG_NAMES[code]}
              </option>
            ))}
          </select>
        </section>

        {accounts && <ChangePassword />}
      </div>

      {/* Pictures: a section of its own, new picture settings go here (item 54); the
          project's style is part of it (item 116). */}
      <div className="stack settings-tab" hidden={tab !== "images"}>
        {projectId && <StyleSettings projectId={projectId} />}
        {/* Pictures: show the prompt before drawing, or draw at once (owner's notes 28.11, item 46). */}
        {settings && (
          <section className="panel pad stack">
            <label className="row">
              <input
                type="checkbox"
                checked={settings.image_show_prompt !== "off"}
                onChange={(e) => {
                  save({ image_show_prompt: e.target.checked ? "" : "off" });
                  setShowPrompt(e.target.checked);
                }}
              />
              <span>{t("settings.show_prompt")}</span>
            </label>
            <p className="muted small">{t("settings.show_prompt.hint")}</p>
          </section>
        )}
      </div>


      <div className="stack settings-tab" hidden={tab !== "connections"}>
        {isAdmin && (
          <section className="panel pad stack">
            <div>
              <h2>{t("settings.connections")}</h2>
              <p className="muted">{t("settings.connections.hint")}</p>
            </div>
            {connections.length === 0 && (
              <p className="faint">{t("settings.connections.empty")}</p>
            )}
            {connections.map((connection) => (
              <div key={connection.id} className="row connection">
                <div className="grow">
                  <b>{connection.name}</b>
                  <div className="muted small">
                    {`${connection.base_url} · ${
                      connection.api_key_hint
                        ? t("settings.key.stored", {
                            hint: connection.api_key_hint,
                          })
                        : t("settings.key.none")
                    }`}
                  </div>
                </div>
                <button
                  className="btn ghost small danger"
                  onClick={() => remove(connection)}
                >
                  {t("app.delete")}
                </button>
              </div>
            ))}
            <AddConnection onAdded={loadConnections} />
          </section>
        )}

        {settings && (
          <section className="panel pad stack">
            <div>
              <h2>{t("settings.models")}</h2>
              <p className="muted">{t("settings.models.hint")}</p>
            </div>
            {/* Each text task has its own model; there is no common one to fall back on here
              (the server still uses a shared default an administrator may have set). */}
            {TEXT_TASKS.map((task) => (
              <ModelPicker
                key={task}
                title={t(`settings.task.${task}`)}
                hint={t(`settings.task.${task}.hint`)}
                noneLabel={t("settings.task.main")}
                kind="text"
                connections={connections}
                connectionId={settings[`text_${task}_connection_id`]}
                model={settings[`text_${task}_model`]}
                onChange={(connectionId, model) =>
                  save({
                    [`text_${task}_connection_id`]: connectionId,
                    [`text_${task}_model`]: model,
                  })
                }
              />
            ))}
            <ModelPicker
              title={t("settings.models.image")}
              kind="image"
              connections={connections}
              connectionId={settings.image_connection_id}
              model={settings.image_model}
              onChange={(connectionId, model) =>
                save({ image_connection_id: connectionId, image_model: model })
              }
            />
            <ModelPicker
              title={t("settings.models.video")}
              kind="video"
              connections={connections}
              connectionId={settings.video_connection_id}
              model={settings.video_model}
              onChange={(connectionId, model) =>
                save({ video_connection_id: connectionId, video_model: model })
              }
            />
          </section>
        )}
      </div>
    </main>
  );
}

/** The open project's name, edited in place: saved on Enter or when the field loses focus. */
function ProjectTitle({
  projectId,
  onError,
}: {
  projectId: string;
  onError: (e: unknown) => void;
}) {
  const { t } = useI18n();
  const [saved, setSaved] = useState<string | null>(null);
  const [value, setValue] = useState("");
  useEffect(() => {
    api.project(projectId).then((p) => {
      setSaved(p.title);
      setValue(p.title);
    }, onError);
  }, [projectId, onError]);

  const commit = () => {
    const title = value.trim();
    if (saved === null || !title || title === saved) {
      setValue(saved ?? "");
      return;
    }
    api.updateProject(projectId, { title }).then((p) => {
      setSaved(p.title);
      setValue(p.title);
    }, onError);
  };

  if (saved === null) return null;
  return (
    <section className="panel pad stack">
      <h2>{t("settings.project_title")}</h2>
      <input
        className="input"
        value={value}
        maxLength={300}
        aria-label={t("settings.project_title")}
        onChange={(e) => setValue(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
    </section>
  );
}

function AddConnection({ onAdded }: { onAdded: () => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [service, setService] = useState<ServiceId>("hubris");
  const [name, setName] = useState("Hubris");
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [error, setError] = useState("");

  if (!open) {
    return (
      <div>
        <button className="btn" onClick={() => setOpen(true)}>
          + {t("settings.add")}
        </button>
      </div>
    );
  }
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    try {
      await api.createConnection({
        kind: "openai",
        name,
        base_url: service === "own" ? url : (SERVICES.find((s) => s.id === service)?.url ?? url),
        api_key: key,
      });
      setOpen(false);
      setName("");
      setUrl("");
      setKey("");
      onAdded();
    } catch (e) {
      setError(errorText(t, e));
    }
  };
  return (
    <form className="stack subform" onSubmit={submit}>
      {
        <>
          <div className="segmented" role="radiogroup" aria-label={t("settings.service")}>
            {SERVICES.map((item) => (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={service === item.id}
                className={service === item.id ? "active" : ""}
                onClick={() => {
                  setService(item.id);
                  setName(item.name);
                }}
              >
                {item.name || t("settings.service.own")}
              </button>
            ))}
          </div>
          {service === "own" && (
            <label className="field">
              {t("settings.url")}
              <input
                className="input"
                value={url}
                required
                placeholder="https://…/v1"
                onChange={(e) => setUrl(e.target.value)}
              />
            </label>
          )}
          <label className="field">
            {t("settings.key")}
            <input
              className="input"
              type="password"
              autoComplete="off"
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
            <span className="faint">{t("settings.key.hint")}</span>
          </label>
        </>
      }
      <label className="field">
        {t("settings.name")}
        <input
          className="input"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="btn primary">{t("app.save")}</button>
        <button type="button" className="btn" onClick={() => setOpen(false)}>
          {t("app.cancel")}
        </button>
      </div>
    </form>
  );
}

/** Text work that may get its own model; empty means the main text model. */
const TEXT_TASKS = ["analysis", "analysis_strong", "chat", "prompts"] as const;

interface PickerProps {
  title: string;
  hint?: string;
  /** The label of "nothing chosen" in the connection list. */
  noneLabel?: string;
  kind: "text" | "image" | "video";
  connections: Connection[];
  connectionId: string;
  model: string;
  onChange: (connectionId: string, model: string) => void;
}

function ModelPicker({
  title,
  hint,
  noneLabel,
  kind,
  connections,
  connectionId,
  model,
  onChange,
}: PickerProps) {
  const { t } = useI18n();
  const [models, setModels] = useState<ModelInfo[] | null>(null);
  const [freeOnly, setFreeOnly] = useState(false);
  const [status, setStatus] = useState("");
  const [failed, setFailed] = useState(false);
  const selected = connections.find((c) => c.id === connectionId);
  const known = !!selected;
  const manual = known && selected.manual;
  // A typed model name is saved when the field is left, not on every letter.
  const [draft, setDraft] = useState(model);
  useEffect(() => setDraft(model), [model]);

  useEffect(() => {
    setModels(null);
    setStatus("");
    if (!known || manual) return;
    let stale = false;
    api.models(connectionId).then(
      (list) => !stale && setModels(list),
      (e) => {
        if (stale) return;
        setModels([]);
        setFailed(true);
        setStatus(errorText(t, e));
      },
    );
    return () => {
      stale = true;
    };
  }, [connectionId, known, manual, t]);

  // A service that says what its models produce gets only the fitting ones offered:
  // text models for text, drawing models for pictures. One that does not shows them all.
  const kindsKnown = models?.some((m) => m.kind !== "unknown") ?? false;
  const anyPrice = models?.some((m) => m.free !== null) ?? false;
  const visible = (models ?? []).filter(
    (m) => (!kindsKnown || m.kind === kind) && (!freeOnly || m.free),
  );
  const test = async () => {
    setFailed(false);
    setStatus(t("settings.testing"));
    try {
      const result = await api.testModel(connectionId, model);
      setStatus(
        t("settings.test.ok", {
          reply: result.reply,
          input: result.input_tokens,
          output: result.output_tokens,
        }),
      );
    } catch (e) {
      setFailed(true);
      setStatus(errorText(t, e));
    }
  };

  return (
    <div className="stack subform">
      <h3>{title}</h3>
      {hint && <p className="muted small">{hint}</p>}
      <div className="row wrap">
        <label className="field grow">
          {t("settings.connection")}
          <select
            className="input"
            value={known ? connectionId : ""}
            onChange={(e) => onChange(e.target.value, "")}
          >
            <option value="">
              {noneLabel ?? t("settings.connection.none")}
            </option>
            {connections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <div className="field grow">
          {t("settings.model")}
          {manual ? (
            <input
              className="input"
              aria-label={t("settings.model")}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={() => draft !== model && onChange(connectionId, draft)}
              onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
            />
          ) : <ModelSelect
            value={model}
            disabled={!known || !models}
            placeholder={
              models || !known
                ? t("settings.model.none")
                : t("settings.models.loading")
            }
            options={[
              // Keep the saved model selectable even when a filter hides it.
              ...(model && !(models ?? []).some((m) => m.id === model)
                ? [{ id: model, name: model, tags: [] }]
                : []),
              ...visible.map((m) => ({
                id: m.id,
                name: m.name || m.id,
                tags: [
                  ...(m.free ? [t("settings.free")] : []),
                  ...(m.vision && kind === "text" ? [t("settings.vision")] : []),
                ],
              })),
            ]}
            onChange={(id) => onChange(connectionId, id)}
          />}
        </div>
      </div>
      {known && models && (
        <div className="row wrap small muted">
          <span>{t("settings.models.count", { n: visible.length })}</span>
          {anyPrice && (
            <label className="row">
              <input
                type="checkbox"
                checked={freeOnly}
                onChange={(e) => setFreeOnly(e.target.checked)}
              />
              {t("settings.free.only")}
            </label>
          )}
          {models.length > 0 && !kindsKnown && (
            <span>{t("settings.kind.unknown")}</span>
          )}
          {kindsKnown && visible.length === 0 && (
            <span>{t(`settings.kind.none.${kind}` as MessageKey)}</span>
          )}
          <span className="spacer" />
          {/* Image models are exercised when the first picture is generated. */}
          {kind === "text" && (
            <button className="btn small" disabled={!model} onClick={test}>
              {t("settings.test")}
            </button>
          )}
        </div>
      )}
      {status && <p className={failed ? "error" : "ok"}>{status}</p>}
    </div>
  );
}

function ChangePassword() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <section className="panel pad row">
      <h2 className="grow">{t("settings.password.title")}</h2>
      <button className="btn" onClick={() => setOpen(true)}>
        {t("settings.password.submit")}
      </button>
      {open && <PasswordDialog onClose={() => setOpen(false)} />}
    </section>
  );
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setMessage("");
    api.changePassword(current, next).then(
      () => {
        setCurrent("");
        setNext("");
        setMessage(t("settings.password.done"));
      },
      (e) => setError(errorText(t, e)),
    );
  };
  return (
    <Modal
      title={t("settings.password.title")}
      onClose={onClose}
      onSubmit={submit}
    >
      <label className="field">
        {t("settings.password.current")}
        <input
          className="input"
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </label>
      <label className="field">
        {t("settings.password.new")}
        <input
          className="input"
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
        />
        <span className="faint">{t("auth.password.hint")}</span>
      </label>
      {error && <p className="error">{error}</p>}
      {message && <p className="notice">{message}</p>}
      <ModalActions
        onCancel={onClose}
        main={
          <button className="btn primary" disabled={!current || !next}>
            {t("settings.password.submit")}
          </button>
        }
      />
    </Modal>
  );
}

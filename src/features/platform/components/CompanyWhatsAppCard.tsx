"use client";

import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, KeyRound, RefreshCw, XCircle } from "lucide-react";
import { WhatsAppService } from "@/features/whatsapp/services/WhatsAppService";
import type {
  OperatorConnection,
  TestConnectionResult,
  UpdateOperatorConnectionPayload,
} from "@/features/whatsapp/types/whatsapp.types";
import { RecordSection } from "@/shared/components/RecordSection";
import Spinner from "@/shared/components/Spinner";
import Switch from "@/shared/components/Switch";
import { extractApiError } from "@/shared/utils/apiError";

interface CompanyWhatsAppCardProps {
  companyId: string;
  onNotify: (message: string) => void;
}

interface Draft {
  isEnabled: boolean;
  url: string;
  number: string;
}

function draftFrom(connection: OperatorConnection): Draft {
  return {
    isEnabled: connection.is_enabled,
    url: connection.provider_base_url ?? "",
    number: connection.whatsapp_number ?? "",
  };
}

const inputClass =
  "w-full rounded-md border border-line bg-surface px-3 py-2 text-base text-fg outline-none transition focus:border-slate focus:ring-2 focus:ring-slate-light disabled:opacity-60 sm:text-sm";

/**
 * Platform operator card: connect a company's WhatsApp (provider URL, number,
 * API key) and switch the feature on or off. Loads its own data. The API key
 * is write-only: it is never prefilled and is cleared from state right after
 * a successful call.
 */
export default function CompanyWhatsAppCard({ companyId, onNotify }: CompanyWhatsAppCardProps) {
  const [connection, setConnection] = useState<OperatorConnection | null>(null);
  const [draft, setDraft] = useState<Draft>({ isEnabled: false, url: "", number: "" });
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  // Write-only secrets: kept only while typing.
  const [newKey, setNewKey] = useState("");
  const [isReplacing, setIsReplacing] = useState(false);
  const [replaceKey, setReplaceKey] = useState("");

  const [isSaving, setIsSaving] = useState(false);
  const [isRotating, setIsRotating] = useState(false);
  const [isTesting, setIsTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setLoadError(null);

    WhatsAppService.getOperatorConnection(companyId)
      .then((data) => {
        if (cancelled) return;
        setConnection(data);
        setDraft(draftFrom(data));
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(extractApiError(err, "Couldn't load the WhatsApp connection."));
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [companyId, reloadKey]);

  function applyConnection(updated: OperatorConnection) {
    setConnection(updated);
    setDraft(draftFrom(updated));
  }

  function buildPayload(current: OperatorConnection): UpdateOperatorConnectionPayload {
    const payload: UpdateOperatorConnectionPayload = {};
    const url = draft.url.trim();
    const number = draft.number.trim();
    if (url !== (current.provider_base_url ?? "")) payload.provider_base_url = url;
    if (number !== (current.whatsapp_number ?? "")) payload.whatsapp_number = number;
    if (draft.isEnabled !== current.is_enabled) payload.is_enabled = draft.isEnabled;
    // The key is only accepted while the company has none yet.
    if (!current.has_key && newKey.trim()) payload.api_key = newKey.trim();
    return payload;
  }

  const payload = connection ? buildPayload(connection) : {};
  const isDirty = Object.keys(payload).length > 0;
  const busy = isSaving || isRotating || isTesting;

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    if (!connection || busy || !isDirty) return;
    setIsSaving(true);
    setError(null);
    try {
      const updated = await WhatsAppService.updateOperatorConnection(companyId, payload);
      applyConnection(updated);
      setNewKey("");
      setTestResult(null);
      onNotify("WhatsApp settings saved");
    } catch (err) {
      // e.g. enabling without a URL or key set.
      setError(extractApiError(err, "Couldn't save the WhatsApp settings. Try again."));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleRotate() {
    const key = replaceKey.trim();
    if (!key || busy) return;
    setIsRotating(true);
    setKeyError(null);
    try {
      const updated = await WhatsAppService.rotateOperatorKey(companyId, key);
      setConnection(updated);
      setReplaceKey("");
      setIsReplacing(false);
      setTestResult(null);
      onNotify("API key replaced");
    } catch (err) {
      setKeyError(extractApiError(err, "Couldn't replace the API key. Try again."));
    } finally {
      setIsRotating(false);
    }
  }

  async function handleTest() {
    if (busy) return;
    setIsTesting(true);
    setTestResult(null);
    setError(null);
    try {
      setTestResult(await WhatsAppService.testOperatorConnection(companyId));
    } catch (err) {
      setError(extractApiError(err, "Couldn't test the connection. Try again."));
    } finally {
      setIsTesting(false);
    }
  }

  function handleDiscard() {
    if (!connection) return;
    setDraft(draftFrom(connection));
    setNewKey("");
    setError(null);
  }

  function update(changes: Partial<Draft>) {
    setDraft((current) => ({ ...current, ...changes }));
    if (error) setError(null);
  }

  return (
    <RecordSection title="WhatsApp">
      <div className="space-y-4 sm:col-span-2">
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-ink-soft">
            <Spinner size="sm" />
            Loading WhatsApp connection…
          </div>
        ) : loadError || !connection ? (
          <div className="flex items-center justify-between gap-3 rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger">
            <p>{loadError ?? "Couldn't load the WhatsApp connection."}</p>
            <button
              type="button"
              onClick={() => setReloadKey((value) => value + 1)}
              className="flex shrink-0 items-center gap-1.5 rounded-md border border-danger/30 px-2.5 py-1 text-xs font-semibold transition hover:bg-surface"
            >
              <RefreshCw size={12} />
              Retry
            </button>
          </div>
        ) : (
          <form onSubmit={(event) => void handleSave(event)} noValidate className="space-y-4">
            <p className="text-sm text-ink-soft">
              Connect this company&apos;s WhatsApp so its chats can be imported as leads. Turning it on needs the
              provider URL and an API key. The WhatsApp number is optional.
            </p>

            <div className="flex items-center justify-between gap-3 rounded-md border border-line px-3 py-2">
              <div className="min-w-0">
                <p className="text-sm font-medium text-fg">Enabled</p>
                <p className="text-xs text-ink-soft">
                  {connection.is_enabled
                    ? connection.is_paused
                      ? "On, but paused by the company."
                      : "On and syncing."
                    : "Off. The company cannot use WhatsApp."}
                </p>
              </div>
              <Switch
                checked={draft.isEnabled}
                onChange={(next) => update({ isEnabled: next })}
                ariaLabel="Enable WhatsApp for this company"
                disabled={isSaving}
                showState
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="wa-provider-url" className="mb-1.5 block text-sm font-medium text-fg">
                  Provider URL
                </label>
                <input
                  id="wa-provider-url"
                  type="url"
                  value={draft.url}
                  onChange={(event) => update({ url: event.target.value })}
                  placeholder="https://"
                  autoComplete="off"
                  disabled={isSaving}
                  className={inputClass}
                />
              </div>
              <div>
                <label htmlFor="wa-number" className="mb-1.5 block text-sm font-medium text-fg">
                  WhatsApp number <span className="font-normal text-ink-soft">(optional)</span>
                </label>
                <input
                  id="wa-number"
                  type="tel"
                  value={draft.number}
                  onChange={(event) => update({ number: event.target.value })}
                  placeholder="+91 98765 43210"
                  autoComplete="off"
                  disabled={isSaving}
                  className={inputClass}
                />
              </div>
            </div>

            {/* API key */}
            <div>
              <span className="mb-1.5 block text-sm font-medium text-fg">API key</span>
              {!connection.has_key ? (
                <>
                  <input
                    type="password"
                    value={newKey}
                    onChange={(event) => {
                      setNewKey(event.target.value);
                      if (error) setError(null);
                    }}
                    aria-label="API key"
                    placeholder="Paste the provider API key"
                    autoComplete="new-password"
                    disabled={isSaving}
                    className={inputClass}
                  />
                  <p className="mt-1 text-xs text-ink-soft">
                    Write-only. It is sent when you save and is never shown again.
                  </p>
                </>
              ) : (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="flex items-center gap-1.5 rounded-full bg-success-soft px-2.5 py-1 text-xs font-semibold text-success">
                      <KeyRound size={12} />
                      Key saved
                    </span>
                    {!isReplacing && (
                      <button
                        type="button"
                        onClick={() => {
                          setIsReplacing(true);
                          setKeyError(null);
                        }}
                        disabled={busy}
                        className="rounded-md border border-line px-3 py-1.5 text-xs font-medium text-fg transition hover:bg-paper disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        Replace key
                      </button>
                    )}
                  </div>

                  {isReplacing && (
                    <div className="space-y-2">
                      <input
                        type="password"
                        value={replaceKey}
                        onChange={(event) => {
                          setReplaceKey(event.target.value);
                          if (keyError) setKeyError(null);
                        }}
                        aria-label="New API key"
                        placeholder="Paste the new API key"
                        autoComplete="new-password"
                        disabled={isRotating}
                        className={inputClass}
                      />
                      {keyError && (
                        <p
                          role="alert"
                          className="animate-shake rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger"
                        >
                          {keyError}
                        </p>
                      )}
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => void handleRotate()}
                          disabled={busy || !replaceKey.trim()}
                          className="flex items-center gap-2 rounded-md bg-ink px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-ink-2 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          {isRotating && <Spinner size="sm" className="border-white/30 border-t-white" />}
                          Save new key
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setIsReplacing(false);
                            setReplaceKey("");
                            setKeyError(null);
                          }}
                          disabled={isRotating}
                          className="rounded-md border border-line px-3 py-1.5 text-xs font-medium text-fg transition hover:bg-paper disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {error && (
              <p
                role="alert"
                className="animate-shake rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger"
              >
                {error}
              </p>
            )}

            {testResult && (
              <div
                role="status"
                className={`flex items-start gap-2 rounded-md border px-3 py-2 text-sm ${
                  testResult.ok
                    ? "border-success/30 bg-success-soft text-success"
                    : "border-danger/30 bg-danger-soft text-danger"
                }`}
              >
                {testResult.ok ? (
                  <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
                ) : (
                  <XCircle size={16} className="mt-0.5 shrink-0" />
                )}
                <div className="min-w-0">
                  <p className="font-medium">{testResult.ok ? "Connection works" : "Connection failed"}</p>
                  <p className="break-words">{testResult.message}</p>
                  {testResult.total_chats !== null && (
                    <p className="text-xs">Chats found: {testResult.total_chats}</p>
                  )}
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-4">
              {isDirty && !isSaving && <span className="mr-auto text-xs text-ink-soft">You have unsaved changes.</span>}
              <button
                type="button"
                onClick={() => void handleTest()}
                disabled={busy}
                className="flex items-center gap-2 rounded-md border border-line px-4 py-2 text-sm font-medium text-fg transition hover:bg-paper disabled:cursor-not-allowed disabled:opacity-60"
              >
                {isTesting && <Spinner size="sm" />}
                Test connection
              </button>
              <button
                type="button"
                onClick={handleDiscard}
                disabled={!isDirty || busy}
                className="rounded-md border border-line px-4 py-2 text-sm font-medium text-fg hover:bg-paper disabled:cursor-not-allowed disabled:opacity-60"
              >
                Discard
              </button>
              <button
                type="submit"
                disabled={!isDirty || busy}
                className="flex items-center gap-2 rounded-md bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink-2 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60"
              >
                {isSaving && <Spinner size="sm" className="border-white/30 border-t-white" />}
                Save
              </button>
            </div>
          </form>
        )}
      </div>
    </RecordSection>
  );
}

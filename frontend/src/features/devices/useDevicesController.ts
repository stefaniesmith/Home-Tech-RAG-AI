import { useEffect, useState } from "react";
import {
  ApiError,
  createDevice,
  deleteDevice,
  editDevice,
  getDevice,
  listDevices,
  uploadManual,
  uploadPolicy,
} from "../../lib/api";
import type {
  Device,
  DeviceFields,
  Session,
  UploadPolicy,
} from "../../lib/types";
import { useDevicePolling } from "./useDevicePolling";

export type DeviceScreen = "list" | "new" | "details" | "edit";
export interface DeviceController {
  devices: Device[];
  policy?: UploadPolicy;
  selected: Device | null;
  view: DeviceScreen;
  loading: boolean;
  error: string;
  notice: string;
  busyMessage: string;
  confirmDelete: boolean;
  deleting: boolean;
  open: (id: string) => Promise<void>;
  refresh: () => Promise<void>;
  save: (values: DeviceFields, ownership: string, file?: File) => Promise<void>;
  remove: () => Promise<void>;
  report: (error: unknown) => void;
  beginAdd: () => void;
  backToList: () => void;
  beginEdit: () => void;
  cancelForm: () => void;
  clearFeedback: () => void;
  retryLoad: () => void;
  requestDelete: () => void;
  keepDevice: () => void;
}
/** Own device requests and mutations while preserving saved-device/upload retry semantics. */
export function useDevicesController({
  session,
  onExpired,
  route,
  onNavigate,
}: {
  session: Session;
  onExpired: () => void;
  route?: string;
  onNavigate?: (path: string) => void;
}): DeviceController {
  const [devices, setDevices] = useState<Device[]>([]);
  const [policy, setPolicy] = useState<UploadPolicy>();
  const [selected, setSelected] = useState<Device | null>(null);
  const [view, setView] = useState<DeviceScreen>("list");
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyMessage, setBusyMessage] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  function report(error: unknown) {
    if (error instanceof ApiError && error.status === 401) onExpired();
    else
      setError(
        error instanceof Error
          ? error.message
          : "The request could not be completed.",
      );
  }
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    Promise.all([listDevices(), uploadPolicy()])
      .then(([rows, limits]) => {
        if (active) {
          setDevices(rows);
          setPolicy(limits);
        }
      })
      .catch((error) => {
        if (active) {
          if (error instanceof ApiError && error.status === 401) onExpired();
          else
            setError(
              error instanceof Error
                ? error.message
                : "Could not load devices.",
            );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [reload, onExpired]);
  useDevicePolling({
    devices,
    selectedId: selected?.id,
    onExpired,
    setDevices,
    setSelected,
    setError,
  });
  useEffect(() => {
    if (!route) return;
    const match = route.match(/^\/devices\/([a-f0-9-]+)(\/edit)?$/);
    if (route === "/devices/new") {
      setView("new");
      return;
    }
    if (!match) {
      setView("list");
      return;
    }
    let active = true;
    getDevice(match[1])
      .then((device) => {
        if (active) {
          setSelected(device);
          setView(match[2] ? "edit" : "details");
        }
      })
      .catch((error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) onExpired();
        else
          setError(
            error instanceof Error ? error.message : "Could not open device.",
          );
      });
    return () => {
      active = false;
    };
  }, [route, onExpired]);

  async function open(id: string) {
    setError("");
    setNotice("");
    setConfirmDelete(false);
    try {
      setSelected(await getDevice(id));
      setView("details");
      onNavigate?.(`/devices/${id}`);
    } catch (error) {
      report(error);
    }
  }
  async function refresh() {
    try {
      setDevices(await listDevices());
      if (selected) setSelected(await getDevice(selected.id));
    } catch (error) {
      report(error);
    }
  }
  async function save(values: DeviceFields, ownership: string, file?: File) {
    setError("");
    setNotice("");
    let saved: Device;
    try {
      saved =
        view === "edit" && selected
          ? await editDevice(selected.id, values, session.csrf_token)
          : await createDevice({ ...values, ownership }, session.csrf_token);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired();
      throw error;
    }
    // A saved device must not be submitted again if its optional PDF fails.
    setSelected(saved);
    setView("details");
    setBusyMessage(file ? "Preparing manual upload…" : "Saving device…");
    try {
      if (file)
        await uploadManual(saved.id, file, session.csrf_token, setBusyMessage);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired();
      else
        setNotice(
          `Device saved. ${error instanceof Error ? error.message : "The manual could not be uploaded."}`,
        );
    } finally {
      try {
        setDevices(await listDevices());
        setSelected(await getDevice(saved.id));
      } catch (error) {
        report(error);
      }
      setBusyMessage("");
      onNavigate?.(`/devices/${saved.id}`);
    }
  }

  async function remove() {
    if (!selected) return;
    setDeleting(true);
    setError("");
    try {
      await deleteDevice(selected.id, session.csrf_token);
      setSelected(null);
      setView("list");
      onNavigate?.("/devices");
      setConfirmDelete(false);
      setDevices(await listDevices());
    } catch (error) {
      report(error);
    } finally {
      setDeleting(false);
    }
  }

  function clearFeedback(): void {
    setError("");
    setNotice("");
  }
  function beginAdd(): void {
    clearFeedback();
    setView("new");
    onNavigate?.("/devices/new");
  }
  function backToList(): void {
    setView("list");
    onNavigate?.("/devices");
    clearFeedback();
  }
  function beginEdit(): void {
    if (!selected) return;
    setView("edit");
    onNavigate?.(`/devices/${selected.id}/edit`);
  }
  function cancelForm(): void {
    setView(selected && view === "edit" ? "details" : "list");
    onNavigate?.(
      selected && view === "edit" ? `/devices/${selected.id}` : "/devices",
    );
  }
  return {
    devices,
    policy,
    selected,
    view,
    loading,
    error,
    notice,
    busyMessage,
    confirmDelete,
    deleting,
    open,
    refresh,
    save,
    remove,
    report,
    beginAdd,
    backToList,
    beginEdit,
    cancelForm,
    clearFeedback,
    retryLoad: () => setReload((value) => value + 1),
    requestDelete: () => setConfirmDelete(true),
    keepDevice: () => setConfirmDelete(false),
  };
}

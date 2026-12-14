import { useEffect } from "react";
import type { Dispatch, SetStateAction } from "react";
import { ApiError, listDevices, getDevice } from "../../lib/api";
import type { Device } from "../../lib/types";

/** Poll only while an accepted manual is pending, and pause requests in hidden tabs. */
export function useDevicePolling({
  devices,
  selectedId,
  onExpired,
  setDevices,
  setSelected,
  setError,
}: {
  devices: Device[];
  selectedId?: string;
  onExpired: () => void;
  setDevices: Dispatch<SetStateAction<Device[]>>;
  setSelected: Dispatch<SetStateAction<Device | null>>;
  setError: Dispatch<SetStateAction<string>>;
}): void {
  const processing = devices.some((device) =>
    [device.manual, device.replacement].some(
      (manual) =>
        manual &&
        ["awaiting_processing", "processing"].includes(
          manual.processing_status,
        ),
    ),
  );
  useEffect(() => {
    if (!processing) return;
    let active = true;
    const timer = window.setInterval(async () => {
      if (document.hidden) return;
      try {
        const [rows, detail] = await Promise.all([
          listDevices(),
          selectedId ? getDevice(selectedId) : Promise.resolve(null),
        ]);
        if (active) {
          setDevices(rows);
          if (detail) setSelected(detail);
        }
      } catch (error) {
        if (active) {
          if (error instanceof ApiError && error.status === 401) onExpired();
          else
            setError(
              error instanceof Error
                ? error.message
                : "Could not refresh processing status.",
            );
        }
      }
    }, 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [processing, selectedId, onExpired, setDevices, setSelected, setError]);
}

import React from 'react';
import { LidarState, TelemetrySummary } from '../types';
import { DiagnosticsPanel } from './DiagnosticsPanel';
import { ReplayControls } from './ReplayControls';

interface Props {
  state: LidarState | null;
  telemetrySnapshot: TelemetrySummary | null;
  recordings: { filename: string; size: number; path: string }[];
  onSendCommand: (cmd: Record<string, any>) => void;
}

export const DiagnosticsWorkspace: React.FC<Props> = ({
  state,
  telemetrySnapshot,
  recordings,
  onSendCommand,
}) => {
  return (
    <div className="h-full overflow-y-auto grid grid-cols-1 lg:grid-cols-12 gap-3 pr-1">
      <div className="lg:col-span-7">
        <DiagnosticsPanel
          state={state}
          telemetrySnapshot={telemetrySnapshot}
          onSendCommand={onSendCommand}
        />
      </div>
      <div className="lg:col-span-5">
        <ReplayControls
          state={state}
          recordings={recordings}
          onSendCommand={onSendCommand}
        />
      </div>
    </div>
  );
};

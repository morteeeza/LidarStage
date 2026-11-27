import React, { useState } from 'react';
import { Monitor, Layers, Maximize, EyeOff } from 'lucide-react';
import { AppConfig, LidarState } from '../types';
import { StageCanvas } from './StageCanvas';
import { StageOutputView } from './StageOutputView';

interface Props {
  state: LidarState | null;
  config: AppConfig | null;
  presentationMode: boolean;
  onTogglePresentation: () => void;
  onToggleFullscreen: () => void;
}

export const StageWorkspace: React.FC<Props> = ({
  state,
  config,
  presentationMode,
  onTogglePresentation,
  onToggleFullscreen,
}) => {
  const [viewMode, setViewMode] = useState<'output' | 'physical'>('output');

  return (
    <div className="h-full flex flex-col gap-2.5 min-h-0">
      {!presentationMode && (
        <div className="cad-panel px-3 py-2 flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setViewMode('output')}
              className={`cad-btn h-7 text-[11.5px] ${viewMode === 'output' ? 'cad-btn-primary' : ''}`}
            >
              <Monitor className="w-3.5 h-3.5" />
              <span>Calibrated Output Surface</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('physical')}
              className={`cad-btn h-7 text-[11.5px] ${viewMode === 'physical' ? 'cad-btn-primary' : ''}`}
            >
              <Layers className="w-3.5 h-3.5" />
              <span>Physical 2D Stage Space</span>
            </button>
          </div>

          <div className="flex items-center gap-2 text-[11px] font-mono text-[#A9B1BC]">
            <span>
              TRACKS: <strong className="text-[#ECEFF4]">{state?.tracks?.length ?? 0}</strong>
            </span>
            <span>
              TOUCHES: <strong className="text-[#6AD279]">{state?.touches?.length ?? 0}</strong>
            </span>
            <button
              type="button"
              onClick={onTogglePresentation}
              className="cad-btn h-7 text-[11px]"
              title="Toggle Clean Presentation View (P)"
            >
              <EyeOff className="w-3.5 h-3.5" />
              <span>Clean View (P)</span>
            </button>
            <button
              type="button"
              onClick={onToggleFullscreen}
              className="cad-btn h-7 text-[11px]"
              title="Toggle Fullscreen (F)"
            >
              <Maximize className="w-3.5 h-3.5" />
              <span>Fullscreen (F)</span>
            </button>
          </div>
        </div>
      )}

      <div className="flex-1 min-h-0 cad-panel overflow-hidden">
        {viewMode === 'output' ? (
          <StageOutputView state={state} presentationMode={presentationMode} />
        ) : (
          <StageCanvas state={state} config={config} presentationMode={presentationMode} />
        )}
      </div>
    </div>
  );
};

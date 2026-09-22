import React, { useState } from 'react';
import { AppConfig, PortInfo, LidarState } from '../types';
import { CheckCircle2, ChevronRight, ChevronLeft, RefreshCw, Save, Sliders, Radio, Activity, Send } from 'lucide-react';

interface SetupWizardProps {
  config: AppConfig | null;
  ports: PortInfo[];
  state: LidarState | null;
  onUpdateConfig: (cfg: AppConfig) => void;
  onSendCommand: (cmd: Record<string, any>) => void;
  onClose?: () => void;
}

export const SetupWizard: React.FC<SetupWizardProps> = ({
  config,
  ports,
  state,
  onUpdateConfig,
  onSendCommand,
  onClose,
}) => {
  const [currentStep, setCurrentStep] = useState(1);
  const [testResult, setTestResult] = useState<string | null>(null);

  if (!config) return null;

  const updateCal = (key: string, val: any) => {
    const updated = {
      ...config,
      calibration: {
        ...config.calibration,
        [key]: val,
      },
    };
    onUpdateConfig(updated);
  };

  const updateSerial = (key: string, val: any) => {
    const updated = {
      ...config,
      serial: {
        ...config.serial,
        [key]: val,
      },
    };
    onUpdateConfig(updated);
  };

  const handleTestOSC = () => {
    onSendCommand({ action: 'test_osc' });
    setTestResult('Sent OSC test message to ' + config.outputs.osc_host + ':' + config.outputs.osc_port);
    setTimeout(() => setTestResult(null), 3000);
  };

  const handleTestUDP = () => {
    onSendCommand({ action: 'test_udp' });
    setTestResult('Sent UDP test packet to ' + config.outputs.udp_host + ':' + config.outputs.udp_port);
    setTimeout(() => setTestResult(null), 3000);
  };

  const handleRefreshPorts = () => {
    onSendCommand({ action: 'list_ports' });
  };

  const handleResetCalibration = () => {
    const updated = {
      ...config,
      calibration: {
        ...config.calibration,
        rect_min_x: -2.0,
        rect_max_x: 2.0,
        rect_min_y: -2.0,
        rect_max_y: 2.0,
        circle_radius: 2.5,
        rotation_deg: 0.0,
        translation_x: 0.0,
        translation_y: 0.0,
        scale_x: 1.0,
        scale_y: 1.0,
        flip_x: false,
        flip_y: false,
      },
    };
    onUpdateConfig(updated);
  };

  return (
    <div
      style={{
        maxWidth: 720,
        margin: '0 auto',
        padding: 30,
        backgroundColor: 'var(--bg-surface)',
        borderRadius: 12,
        border: '1px solid var(--border-subtle)',
      }}
    >
      {/* Wizard Step Stepper Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 28 }}>
        {[
          { num: 1, title: 'Connect Sensor', icon: Radio },
          { num: 2, title: 'Verify Live Scan', icon: Activity },
          { num: 3, title: 'Active Zone', icon: Sliders },
          { num: 4, title: 'Outputs & Save', icon: Send },
        ].map((s) => {
          const Icon = s.icon;
          const isActive = currentStep === s.num;
          const isDone = currentStep > s.num;
          return (
            <div
              key={s.num}
              onClick={() => setCurrentStep(s.num)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                cursor: 'pointer',
                opacity: isActive ? 1 : isDone ? 0.8 : 0.4,
              }}
            >
              <div
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: '50%',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 12,
                  fontWeight: 700,
                  backgroundColor: isActive ? 'var(--accent-cyan)' : isDone ? '#10b981' : 'var(--bg-surface-active)',
                  color: isActive ? '#000' : '#fff',
                }}
              >
                {isDone ? <CheckCircle2 size={16} /> : s.num}
              </div>
              <span style={{ fontSize: 13, fontWeight: 600 }}>{s.title}</span>
            </div>
          );
        })}
      </div>

      <div style={{ minHeight: 340 }}>
        {/* Step 1: Connect Sensor */}
        {currentStep === 1 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div>
              <h3 style={{ fontSize: 18, marginBottom: 6 }}>1. Select Hardware Serial Device</h3>
              <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Plug in your D500 / STL-19P USB-UART adapter. LidarStage auto-discovers serial ports on Windows.
              </p>
            </div>

            <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
              <div style={{ flex: 1 }}>
                <label style={{ display: 'block', fontSize: 12, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  Serial Port
                </label>
                <select
                  value={config.serial.port}
                  onChange={(e) => updateSerial('port', e.target.value)}
                  style={{
                    width: '100%',
                    padding: '10px 14px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 6,
                    color: '#fff',
                    fontSize: 13,
                  }}
                >
                  <option value="AUTO">AUTO (Detect D500 / USB-Serial)</option>
                  {ports.map((p) => (
                    <option key={p.port} value={p.port}>
                      {p.port} — {p.description || 'Serial Device'}
                    </option>
                  ))}
                </select>
              </div>

              <button
                onClick={handleRefreshPorts}
                style={{
                  marginTop: 22,
                  padding: '10px 14px',
                  backgroundColor: 'var(--bg-surface-hover)',
                  border: '1px solid var(--border-strong)',
                  borderRadius: 6,
                  color: 'var(--text-secondary)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  fontSize: 13,
                }}
              >
                <RefreshCw size={14} /> Refresh
              </button>
            </div>

            <div style={{ display: 'flex', gap: 16 }}>
              <div style={{ flex: 1 }}>
                <label style={{ display: 'block', fontSize: 12, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  Baud Rate
                </label>
                <select
                  value={config.serial.baudrate}
                  onChange={(e) => updateSerial('baudrate', parseInt(e.target.value))}
                  style={{
                    width: '100%',
                    padding: '10px 14px',
                    backgroundColor: 'var(--bg-surface-active)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 6,
                    color: '#fff',
                    fontSize: 13,
                  }}
                >
                  <option value={230400}>230400 (D500 / STL-19P / LD19 standard)</option>
                  <option value={115200}>115200 (LD14 fallback)</option>
                </select>
              </div>

              <div style={{ flex: 1 }}>
                <label style={{ display: 'block', fontSize: 12, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  Source Stream Mode
                </label>
                <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
                  <button
                    onClick={() => onSendCommand({ action: 'set_source', source: 'serial' })}
                    style={{
                      flex: 1,
                      padding: '8px 12px',
                      borderRadius: 6,
                      fontSize: 12,
                      fontWeight: 600,
                      backgroundColor: state?.source === 'serial' ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                      color: state?.source === 'serial' ? '#000' : '#fff',
                      border: '1px solid var(--border-subtle)',
                    }}
                  >
                    Hardware Serial
                  </button>
                  <button
                    onClick={() => onSendCommand({ action: 'set_source', source: 'mock' })}
                    style={{
                      flex: 1,
                      padding: '8px 12px',
                      borderRadius: 6,
                      fontSize: 12,
                      fontWeight: 600,
                      backgroundColor: state?.source === 'mock' ? 'var(--accent-cyan)' : 'var(--bg-surface-active)',
                      color: state?.source === 'mock' ? '#000' : '#fff',
                      border: '1px solid var(--border-subtle)',
                    }}
                  >
                    Synthetic Preview
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Step 2: Verify Live Scan */}
        {currentStep === 2 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div>
              <h3 style={{ fontSize: 18, marginBottom: 6 }}>2. Verify Live Sensor Health</h3>
              <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Confirm that valid point cloud packets are arriving with correct rotational velocity.
              </p>
            </div>

            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(3, 1fr)',
                gap: 14,
                padding: 18,
                backgroundColor: 'var(--bg-base)',
                borderRadius: 8,
                border: '1px solid var(--border-subtle)',
              }}
            >
              <div>
                <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>ROTATION SPEED</span>
                <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: 'var(--accent-cyan)' }}>
                  {state?.speed_hz ?? 0} Hz
                </p>
                <span style={{ fontSize: 11, color: '#10b981' }}>Nominal: 10 Hz</span>
              </div>
              <div>
                <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>POINT CLOUD SIZE</span>
                <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: '#38bdf8' }}>
                  {state?.point_count ?? 0} pts
                </p>
                <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>Per 360° Revolution</span>
              </div>
              <div>
                <span style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>CRC ERROR RATE</span>
                <p className="mono" style={{ fontSize: 22, fontWeight: 700, color: state?.diagnostics.crc_failures === 0 ? '#10b981' : '#f43f5e' }}>
                  {state?.diagnostics.crc_failures ?? 0}
                </p>
                <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>Checksum Failures</span>
              </div>
            </div>

            <div style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.6 }}>
              {state?.connected ? (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#10b981' }}>
                  <CheckCircle2 size={18} /> Sensor is actively streaming points on {state.port}. Proceed to calibration.
                </div>
              ) : (
                <div style={{ color: '#f59e0b' }}>
                  Awaiting serial data... Verify USB connection or test using Synthetic Preview.
                </div>
              )}
            </div>
          </div>
        )}

        {/* Step 3: Active Zone & Calibration */}
        {currentStep === 3 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div>
              <h3 style={{ fontSize: 18, marginBottom: 6 }}>3. Define Active Interaction Boundary</h3>
              <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Set the physical area where visitor presence triggers visual and digital events.
              </p>
            </div>

            {/* Zone Shape Selector */}
            <div style={{ display: 'flex', gap: 12 }}>
              <button
                onClick={() => updateCal('zone_shape', 'RECTANGLE')}
                style={{
                  flex: 1,
                  padding: '10px 16px',
                  borderRadius: 6,
                  fontWeight: 600,
                  fontSize: 13,
                  backgroundColor: config.calibration.zone_shape === 'RECTANGLE' ? '#38bdf8' : 'var(--bg-surface-active)',
                  color: config.calibration.zone_shape === 'RECTANGLE' ? '#000' : '#fff',
                }}
              >
                Rectangular Zone
              </button>
              <button
                onClick={() => updateCal('zone_shape', 'CIRCLE')}
                style={{
                  flex: 1,
                  padding: '10px 16px',
                  borderRadius: 6,
                  fontWeight: 600,
                  fontSize: 13,
                  backgroundColor: config.calibration.zone_shape === 'CIRCLE' ? '#a855f7' : 'var(--bg-surface-active)',
                  color: config.calibration.zone_shape === 'CIRCLE' ? '#000' : '#fff',
                }}
              >
                Circular Zone
              </button>
            </div>

            {/* Shape-specific sliders */}
            {config.calibration.zone_shape === 'RECTANGLE' ? (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                <div>
                  <label style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                    Width Bounds (X): {config.calibration.rect_min_x}m to {config.calibration.rect_max_x}m
                  </label>
                  <input
                    type="range"
                    min={-5}
                    max={0}
                    step={0.1}
                    value={config.calibration.rect_min_x}
                    onChange={(e) => updateCal('rect_min_x', parseFloat(e.target.value))}
                    style={{ width: '100%', marginTop: 8 }}
                  />
                  <input
                    type="range"
                    min={0}
                    max={5}
                    step={0.1}
                    value={config.calibration.rect_max_x}
                    onChange={(e) => updateCal('rect_max_x', parseFloat(e.target.value))}
                    style={{ width: '100%', marginTop: 4 }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                    Depth Bounds (Y): {config.calibration.rect_min_y}m to {config.calibration.rect_max_y}m
                  </label>
                  <input
                    type="range"
                    min={-5}
                    max={0}
                    step={0.1}
                    value={config.calibration.rect_min_y}
                    onChange={(e) => updateCal('rect_min_y', parseFloat(e.target.value))}
                    style={{ width: '100%', marginTop: 8 }}
                  />
                  <input
                    type="range"
                    min={0}
                    max={5}
                    step={0.1}
                    value={config.calibration.rect_max_y}
                    onChange={(e) => updateCal('rect_max_y', parseFloat(e.target.value))}
                    style={{ width: '100%', marginTop: 4 }}
                  />
                </div>
              </div>
            ) : (
              <div>
                <label style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Interaction Radius: {config.calibration.circle_radius.toFixed(1)} meters
                </label>
                <input
                  type="range"
                  min={0.5}
                  max={6.0}
                  step={0.1}
                  value={config.calibration.circle_radius}
                  onChange={(e) => updateCal('circle_radius', parseFloat(e.target.value))}
                  style={{ width: '100%', marginTop: 8 }}
                />
              </div>
            )}

            {/* Rotation and Inversion */}
            <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr', gap: 14, alignItems: 'center' }}>
              <div>
                <label style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Mounting Orientation Angle: {config.calibration.rotation_deg}°
                </label>
                <input
                  type="range"
                  min={-180}
                  max={180}
                  step={1}
                  value={config.calibration.rotation_deg}
                  onChange={(e) => updateCal('rotation_deg', parseFloat(e.target.value))}
                  style={{ width: '100%', marginTop: 8 }}
                />
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={config.calibration.flip_x}
                  onChange={(e) => updateCal('flip_x', e.target.checked)}
                />
                Flip X Axis
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={config.calibration.flip_y}
                  onChange={(e) => updateCal('flip_y', e.target.checked)}
                />
                Flip Y Axis
              </label>
            </div>

            <button
              onClick={handleResetCalibration}
              style={{
                alignSelf: 'flex-start',
                padding: '6px 12px',
                fontSize: 12,
                backgroundColor: 'transparent',
                color: 'var(--text-tertiary)',
                textDecoration: 'underline',
              }}
            >
              Reset Zone to Default
            </button>
          </div>
        )}

        {/* Step 4: Outputs & Save */}
        {currentStep === 4 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div>
              <h3 style={{ fontSize: 18, marginBottom: 6 }}>4. Configure Destination Outputs</h3>
              <p style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Test integration with TouchDesigner, Unreal, Unity, or media servers.
              </p>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
              {/* OSC Config */}
              <div style={{ padding: 16, backgroundColor: 'var(--bg-base)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                  <span style={{ fontWeight: 600, fontSize: 14 }}>OSC Protocol</span>
                  <input
                    type="checkbox"
                    checked={config.outputs.osc_enabled}
                    onChange={(e) => {
                      onUpdateConfig({
                        ...config,
                        outputs: { ...config.outputs, osc_enabled: e.target.checked },
                      });
                    }}
                  />
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div>Host: <strong className="mono" style={{ color: '#fff' }}>{config.outputs.osc_host}</strong></div>
                  <div>Port: <strong className="mono" style={{ color: '#fff' }}>{config.outputs.osc_port}</strong></div>
                  <div>Prefix: <strong className="mono" style={{ color: '#fff' }}>{config.outputs.osc_prefix}</strong></div>
                </div>
                <button
                  onClick={handleTestOSC}
                  style={{
                    marginTop: 14,
                    width: '100%',
                    padding: '8px 12px',
                    borderRadius: 6,
                    backgroundColor: 'var(--bg-surface-hover)',
                    border: '1px solid var(--border-strong)',
                    color: '#fff',
                    fontSize: 12,
                    fontWeight: 600,
                  }}
                >
                  Send OSC Test Message
                </button>
              </div>

              {/* UDP JSON Config */}
              <div style={{ padding: 16, backgroundColor: 'var(--bg-base)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                  <span style={{ fontWeight: 600, fontSize: 14 }}>UDP JSON Stream</span>
                  <input
                    type="checkbox"
                    checked={config.outputs.udp_enabled}
                    onChange={(e) => {
                      onUpdateConfig({
                        ...config,
                        outputs: { ...config.outputs, udp_enabled: e.target.checked },
                      });
                    }}
                  />
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div>Host: <strong className="mono" style={{ color: '#fff' }}>{config.outputs.udp_host}</strong></div>
                  <div>Port: <strong className="mono" style={{ color: '#fff' }}>{config.outputs.udp_port}</strong></div>
                  <div>Format: <strong className="mono" style={{ color: '#fff' }}>Compact JSON</strong></div>
                </div>
                <button
                  onClick={handleTestUDP}
                  style={{
                    marginTop: 14,
                    width: '100%',
                    padding: '8px 12px',
                    borderRadius: 6,
                    backgroundColor: 'var(--bg-surface-hover)',
                    border: '1px solid var(--border-strong)',
                    color: '#fff',
                    fontSize: 12,
                    fontWeight: 600,
                  }}
                >
                  Send UDP Test Packet
                </button>
              </div>
            </div>

            {testResult && (
              <div style={{ padding: 10, backgroundColor: 'rgba(0,255,170,0.1)', border: '1px solid var(--accent-cyan)', borderRadius: 6, color: 'var(--accent-cyan)', fontSize: 12 }}>
                {testResult}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Stepper Footer Controls */}
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 28, paddingTop: 18, borderTop: '1px solid var(--border-subtle)' }}>
        <button
          onClick={() => setCurrentStep((s) => Math.max(1, s - 1))}
          disabled={currentStep === 1}
          style={{
            padding: '10px 18px',
            backgroundColor: 'transparent',
            border: '1px solid var(--border-strong)',
            borderRadius: 6,
            color: currentStep === 1 ? 'var(--text-tertiary)' : '#fff',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 13,
            cursor: currentStep === 1 ? 'default' : 'pointer',
          }}
        >
          <ChevronLeft size={16} /> Back
        </button>

        {currentStep < 4 ? (
          <button
            onClick={() => setCurrentStep((s) => Math.min(4, s + 1))}
            style={{
              padding: '10px 22px',
              backgroundColor: 'var(--accent-cyan)',
              borderRadius: 6,
              color: '#000',
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              fontSize: 13,
            }}
          >
            Next <ChevronRight size={16} />
          </button>
        ) : (
          <button
            onClick={() => {
              onSendCommand({ action: 'update_config', config });
              if (onClose) onClose();
            }}
            style={{
              padding: '10px 24px',
              backgroundColor: '#10b981',
              borderRadius: 6,
              color: '#fff',
              fontWeight: 700,
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              fontSize: 13,
            }}
          >
            <Save size={16} /> Save Profile & Launch
          </button>
        )}
      </div>
    </div>
  );
};

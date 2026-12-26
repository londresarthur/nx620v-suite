import React, { useMemo } from 'react';
import { CssBaseline, ThemeProvider, useMediaQuery } from '@mui/material';
import { AppProvider, useApp } from './context/AppContext';
import { createM3Theme } from './theme/m3Theme';
import { AppShell } from './components/AppShell';
import { GlobalModals } from './components/GlobalModals';
import { OverviewPage } from './pages/OverviewPage';
import { SpeedtestPage } from './pages/SpeedtestPage';
import { StarlinkPage } from './pages/StarlinkPage';
import { WifiPage } from './pages/WifiPage';
import { AnatelPage } from './pages/AnatelPage';
import { RadioPage } from './pages/RadioPage';
import { AntennaMimoPage } from './pages/AntennaMimoPage';
import { HardwarePage } from './pages/HardwarePage';
import { CommsPage } from './pages/CommsPage';
import { EsimPage } from './pages/EsimPage';
import { EngineeringPage } from './pages/EngineeringPage';

const ThemedContent: React.FC = () => {
  const { activeTab, themePref } = useApp();
  const prefersDark = useMediaQuery('(prefers-color-scheme: dark)');

  const resolvedMode = themePref === 'system' ? (prefersDark ? 'dark' : 'light') : themePref;
  const theme = useMemo(() => createM3Theme(resolvedMode), [resolvedMode]);

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <AppShell>
        {activeTab === 'live' && <OverviewPage />}
        {activeTab === 'speedtest' && <SpeedtestPage />}
        {activeTab === 'starlink' && <StarlinkPage />}
        {activeTab === 'wifi' && <WifiPage />}
        {activeTab === 'anatel' && <AnatelPage />}
        {activeTab === 'radio' && <RadioPage />}
        {activeTab === 'mimo' && <AntennaMimoPage />}
        {activeTab === 'hardware' && <HardwarePage />}
        {activeTab === 'comms' && <CommsPage />}
        {activeTab === 'esim' && <EsimPage />}
        {activeTab === 'eng' && <EngineeringPage />}
      </AppShell>
      <GlobalModals />
    </ThemeProvider>
  );
};

export const App: React.FC = () => (
  <AppProvider>
    <ThemedContent />
  </AppProvider>
);

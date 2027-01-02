import { createTheme, type PaletteMode } from '@mui/material/styles';

export interface M3Tokens {
  surface: string;
  surfaceDim: string;
  surfaceContainerLowest: string;
  surfaceContainerLow: string;
  surfaceContainer: string;
  surfaceContainerHigh: string;
  surfaceContainerHighest: string;
  onSurface: string;
  onSurfaceVariant: string;
  outline: string;
  outlineVariant: string;
  primaryContainer: string;
  onPrimaryContainer: string;
  secondaryContainer: string;
  onSecondaryContainer: string;
  tertiary: string;
  onTertiary: string;
  tertiaryContainer: string;
  onTertiaryContainer: string;
  errorContainer: string;
  onErrorContainer: string;
  successContainer: string;
  onSuccessContainer: string;
  warningContainer: string;
  onWarningContainer: string;
  infoContainer: string;
  onInfoContainer: string;
  monoFont: string;
}

declare module '@mui/material/styles' {
  interface Theme {
    m3: M3Tokens;
  }
  interface ThemeOptions {
    m3?: M3Tokens;
  }
}

const MONO_FONT = "'JetBrains Mono', 'Cascadia Code', Consolas, monospace";

const LIGHT_M3: M3Tokens = {
  surface: '#F9F9FF',
  surfaceDim: '#D9D9E0',
  surfaceContainerLowest: '#FFFFFF',
  surfaceContainerLow: '#F3F3FA',
  surfaceContainer: '#EDEDF4',
  surfaceContainerHigh: '#E7E8EE',
  surfaceContainerHighest: '#E2E2E9',
  onSurface: '#191C20',
  onSurfaceVariant: '#44474E',
  outline: '#74777F',
  outlineVariant: '#C4C6D0',
  primaryContainer: '#D8E2FF',
  onPrimaryContainer: '#001A41',
  secondaryContainer: '#DBE2F9',
  onSecondaryContainer: '#141B2C',
  tertiary: '#705575',
  onTertiary: '#FFFFFF',
  tertiaryContainer: '#FAD8FD',
  onTertiaryContainer: '#29132E',
  errorContainer: '#FFDAD6',
  onErrorContainer: '#410002',
  successContainer: '#C8F1D5',
  onSuccessContainer: '#073B1D',
  warningContainer: '#FFDEA6',
  onWarningContainer: '#2B1700',
  infoContainer: '#CBE7FF',
  onInfoContainer: '#001E30',
  monoFont: MONO_FONT,
};

const DARK_M3: M3Tokens = {
  surface: '#111318',
  surfaceDim: '#111318',
  surfaceContainerLowest: '#0C0E13',
  surfaceContainerLow: '#191C20',
  surfaceContainer: '#1D2024',
  surfaceContainerHigh: '#282A2F',
  surfaceContainerHighest: '#33353A',
  onSurface: '#E2E2E9',
  onSurfaceVariant: '#C4C6D0',
  outline: '#8E9099',
  outlineVariant: '#44474E',
  primaryContainer: '#1B438F',
  onPrimaryContainer: '#D8E2FF',
  secondaryContainer: '#3E4759',
  onSecondaryContainer: '#DBE2F9',
  tertiary: '#DDBCE0',
  onTertiary: '#3F2844',
  tertiaryContainer: '#573E5C',
  onTertiaryContainer: '#FAD8FD',
  errorContainer: '#93000A',
  onErrorContainer: '#FFDAD6',
  successContainer: '#14532D',
  onSuccessContainer: '#BBF7D0',
  warningContainer: '#5C3B00',
  onWarningContainer: '#FFDEA6',
  infoContainer: '#004A6E',
  onInfoContainer: '#CBE7FF',
  monoFont: MONO_FONT,
};

export function createM3Theme(mode: PaletteMode) {
  const m3 = mode === 'dark' ? DARK_M3 : LIGHT_M3;
  const primaryMain = mode === 'dark' ? '#ADC6FF' : '#355CA8';
  const primaryContrast = mode === 'dark' ? '#002E69' : '#FFFFFF';
  const secondaryMain = mode === 'dark' ? '#BFC6DC' : '#575E71';
  const secondaryContrast = mode === 'dark' ? '#1A202E' : '#FFFFFF';
  const errorMain = mode === 'dark' ? '#FFB4AB' : '#BA1A1A';
  const errorContrast = mode === 'dark' ? '#690005' : '#FFFFFF';
  const successMain = mode === 'dark' ? '#6EE7B7' : '#1B7F46';
  const successContrast = mode === 'dark' ? '#052E16' : '#FFFFFF';
  const warningMain = mode === 'dark' ? '#FBBF24' : '#A15C00';
  const warningContrast = mode === 'dark' ? '#2B1700' : '#FFFFFF';
  const infoMain = mode === 'dark' ? '#7DD3FC' : '#026AA7';
  const infoContrast = mode === 'dark' ? '#001E30' : '#FFFFFF';

  return createTheme({
    m3,
    palette: {
      mode,
      primary: { main: primaryMain, contrastText: primaryContrast },
      secondary: { main: secondaryMain, contrastText: secondaryContrast },
      error: { main: errorMain, contrastText: errorContrast },
      success: { main: successMain, contrastText: successContrast },
      warning: { main: warningMain, contrastText: warningContrast },
      info: { main: infoMain, contrastText: infoContrast },
      background: {
        default: m3.surface,
        paper: m3.surfaceContainerLow,
      },
      text: {
        primary: m3.onSurface,
        secondary: m3.onSurfaceVariant,
      },
      divider: m3.outlineVariant,
    },
    shape: {
      // MUI multiplies sx borderRadius numbers by shape.borderRadius; keep base unit 4px
      // so borderRadius 2/2.5/3 render as 8/10/12px instead of giant 24/30/36px pills.
      borderRadius: 4,
    },
    typography: {
      fontFamily: "'Roboto', system-ui, -apple-system, sans-serif",
      h5: { fontWeight: 500, letterSpacing: 0 },
      h6: { fontWeight: 500, fontSize: '1.05rem', letterSpacing: 0 },
      subtitle1: { fontWeight: 500, fontSize: '0.95rem' },
      subtitle2: { fontWeight: 500, fontSize: '0.85rem', letterSpacing: '0.01em' },
      body2: { fontSize: '0.84rem' },
      caption: { fontSize: '0.75rem' },
      button: { textTransform: 'none', fontWeight: 500, letterSpacing: '0.01em' },
    },
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            backgroundColor: m3.surface,
            color: m3.onSurface,
            margin: 0,
            scrollbarWidth: 'thin',
          },
        },
      },
      MuiPaper: {
        defaultProps: { elevation: 0 },
        styleOverrides: {
          root: {
            backgroundImage: 'none',
          },
          outlined: {
            borderColor: m3.outlineVariant,
          },
        },
      },
      MuiCard: {
        defaultProps: { elevation: 0 },
        styleOverrides: {
          root: {
            borderRadius: 16,
            backgroundColor: m3.surfaceContainerLow,
            border: `1px solid ${m3.outlineVariant}`,
            backgroundImage: 'none',
          },
        },
      },
      MuiCardHeader: {
        styleOverrides: {
          root: {
            padding: '14px 16px 8px 16px',
            flexWrap: 'wrap',
            rowGap: 8,
            columnGap: 12,
            alignItems: 'center',
          },
          content: {
            minWidth: 0,
            flex: '1 1 200px',
          },
          action: {
            marginTop: 0,
            marginRight: 0,
            marginBottom: 0,
            alignSelf: 'center',
            maxWidth: '100%',
            flex: '0 1 auto',
          },
          title: {
            fontSize: '0.95rem',
            fontWeight: 500,
            color: m3.onSurface,
          },
          subheader: {
            fontSize: '0.76rem',
            color: m3.onSurfaceVariant,
            wordBreak: 'break-word',
          },
        },
      },
      MuiCardContent: {
        styleOverrides: {
          root: {
            padding: '10px 16px 16px 16px',
            '&:last-child': { paddingBottom: 16 },
          },
        },
      },
      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: {
          root: {
            borderRadius: 9999,
            textTransform: 'none',
            fontWeight: 500,
          },
          sizeSmall: {
            padding: '4px 14px',
            fontSize: '0.8rem',
          },
          outlined: {
            borderColor: m3.outline,
          },
        },
      },
      MuiChip: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            fontWeight: 500,
          },
          outlined: {
            borderColor: m3.outlineVariant,
          },
        },
      },
      MuiDialog: {
        styleOverrides: {
          paper: {
            borderRadius: 28,
            backgroundColor: m3.surfaceContainerHigh,
            border: `1px solid ${m3.outlineVariant}`,
            padding: 4,
          },
        },
      },
      MuiOutlinedInput: {
        styleOverrides: {
          root: {
            borderRadius: 12,
            '& .MuiOutlinedInput-notchedOutline': {
              borderColor: m3.outlineVariant,
            },
          },
        },
      },
      MuiToggleButtonGroup: {
        styleOverrides: {
          root: {
            borderRadius: 9999,
            maxWidth: '100%',
          },
          grouped: {
            borderColor: m3.outline,
            textTransform: 'none',
            fontWeight: 500,
            fontSize: '0.78rem',
            padding: '4px 11px',
            minWidth: 0,
            whiteSpace: 'nowrap',
            '&.Mui-selected': {
              backgroundColor: m3.secondaryContainer,
              color: m3.onSecondaryContainer,
              '&:hover': {
                backgroundColor: m3.secondaryContainer,
              },
            },
          },
          firstButton: {
            borderTopLeftRadius: 9999,
            borderBottomLeftRadius: 9999,
          },
          lastButton: {
            borderTopRightRadius: 9999,
            borderBottomRightRadius: 9999,
          },
          middleButton: {
            borderRadius: 0,
          },
        },
      },
      MuiTableCell: {
        styleOverrides: {
          root: {
            borderBottomColor: m3.outlineVariant,
            padding: '6px 10px',
            fontSize: '0.8rem',
          },
          head: {
            fontWeight: 600,
            color: m3.onSurfaceVariant,
            backgroundColor: m3.surfaceContainer,
            whiteSpace: 'nowrap',
          },
        },
      },
      MuiTooltip: {
        styleOverrides: {
          tooltip: {
            borderRadius: 8,
            backgroundColor: m3.surfaceContainerHighest,
            color: m3.onSurface,
            border: `1px solid ${m3.outlineVariant}`,
            fontSize: '0.75rem',
          },
        },
      },
      MuiAlert: {
        styleOverrides: {
          root: {
            borderRadius: 12,
          },
        },
      },
    },
  });
}

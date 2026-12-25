import type { Metadata } from 'next';
import { Instrument_Sans, Newsreader } from 'next/font/google';
import type { ReactNode } from 'react';

import './globals.css';

const sans = Instrument_Sans({ subsets: ['latin'], variable: '--font-sans' });
const serif = Newsreader({ subsets: ['latin'], axes: ['opsz'], variable: '--font-serif' });

export const metadata: Metadata = {
  title: 'FootNote',
  description: 'Quick answers from your reports, with the page to prove them',
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${serif.variable}`}>
      <body>{children}</body>
    </html>
  );
}

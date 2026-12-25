// Runs before each call is passed on to the server. It says who is calling, because the server only
// sees this site. The server believes it because of the secret, which never reaches the browser.

import { NextResponse, type NextRequest } from 'next/server';

const MOST_MEGABYTES = Number(process.env.UPLOAD_MEGABYTES ?? 50);

export const config = { matcher: '/api/:path*' };

export function proxy(request: NextRequest) {
  if (request.headers.has('transfer-encoding')) {
    return NextResponse.json({ detail: 'Please say how long the request is.' }, { status: 411 });
  }
  // Without this, Next.js would cut a longer file short and pass on the first part.
  if (Number(request.headers.get('content-length')) > MOST_MEGABYTES * 1_000_000) {
    return NextResponse.json({ detail: `The file is larger than ${MOST_MEGABYTES} MB.` }, { status: 413 });
  }

  // The host in front of this site adds the last address. Anything before it could be made up.
  const addresses = request.headers.get('x-forwarded-for')?.split(',') ?? [];
  const headers = new Headers(request.headers);
  headers.set('x-visitor-address', addresses.at(-1)?.trim() ?? '');
  headers.set('x-page-secret', process.env.PAGE_SECRET ?? '');
  return NextResponse.next({ request: { headers } });
}

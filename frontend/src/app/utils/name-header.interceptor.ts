import { HttpInterceptorFn } from '@angular/common/http';
import { headerName } from './names';

/** Sem isto o navegador nem envia o pedido de quem tem nome fora do Latin-1. */
export const nameHeaderInterceptor: HttpInterceptorFn = (request, next) => {
  const name = request.headers.get('X-Summoner-Name');
  return next(name ? request.clone({ setHeaders: { 'X-Summoner-Name': headerName(name) } }) : request);
};

/**
 * O servidor sabe quem pede pela sessão do app (E171). Vai em todo pedido ao servidor
 * dele, e só a ele: nunca ao Data Dragon nem a terceiros.
 */
export const sessionHeaderInterceptor: HttpInterceptorFn = (request, next) => {
  const electron = (globalThis as any).window?.electronAPI;
  const server = String(electron?.getBackendApiUrl?.() || '').trim().replace(/\/+$/, '');
  const session = String(electron?.getSessionContext?.()?.customSessionId || '').trim();
  return next(server && session && request.url.startsWith(`${server}/`)
    ? request.clone({ setHeaders: { 'X-Custom-Session-Id': session } })
    : request);
};

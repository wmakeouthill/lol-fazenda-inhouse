import { HttpInterceptorFn } from '@angular/common/http';
import { headerName } from './names';

/** Sem isto o navegador nem envia o pedido de quem tem nome fora do Latin-1. */
export const nameHeaderInterceptor: HttpInterceptorFn = (request, next) => {
  const name = request.headers.get('X-Summoner-Name');
  return next(name ? request.clone({ setHeaders: { 'X-Summoner-Name': headerName(name) } }) : request);
};

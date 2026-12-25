import { ApplicationRef, Component, EnvironmentInjector, Injectable, createComponent, inject, input, output } from '@angular/core';
import { ModalKeysDirective } from '../../utils/modal-keys';

/** Pergunta do app, no lugar da caixa nativa do sistema. Esc e Voltar dizem não. */
@Component({
  selector: 'app-confirm-dialog',
  standalone: true,
  imports: [ModalKeysDirective],
  template: `
    <div class="confirm-overlay">
      <div class="confirm-dialog" role="alertdialog" aria-modal="true" appModal (appEscape)="answered.emit(false)">
        <p>{{ message() }}</p>
        <div class="confirm-dialog-actions">
          @if (dismissLabel()) {
            <button type="button" class="dismiss" (click)="answered.emit(false)">{{ dismissLabel() }}</button>
          }
          <button type="button" class="accept" (click)="answered.emit(true)">{{ confirmLabel() }}</button>
        </div>
      </div>
    </div>
  `,
  styles: `
    .confirm-overlay { position: fixed; inset: 0; z-index: 20000; display: flex; align-items: center; justify-content: center; padding: 16px; background: rgba(1, 10, 19, 0.8); }
    .confirm-dialog { width: 100%; max-width: 420px; padding: 24px; border: 2px solid #c89b3c; border-radius: 8px; background: #1e2328; color: #f0e6d2; font-size: 16px; line-height: 1.4; }
    p { margin: 0 0 20px; }
    .confirm-dialog-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 12px; }
    button { padding: 10px 18px; border: 1px solid #5b5a56; border-radius: 4px; background: transparent; color: inherit; font: inherit; font-weight: 600; white-space: nowrap; cursor: pointer; }
    .accept { border-color: #e84057; background: #c0283e; color: #fff; }
  `,
})
export class ConfirmDialogComponent {
  message = input('');
  confirmLabel = input('Confirmar');
  dismissLabel = input('Voltar');
  answered = output<boolean>();
}

@Injectable({ providedIn: 'root' })
export class ConfirmService {
  private readonly app = inject(ApplicationRef);
  private readonly injector = inject(EnvironmentInjector);

  /** Número da partida em andamento. O App informa; sem ele, nada é conferido. */
  currentMatch?: () => unknown;
  private readonly checks = new Set<(dismiss?: boolean) => void>();

  /** Fecha, como "não", as perguntas sobre uma partida que acabou ou mudou (E262). */
  recheck(): void {
    this.checks.forEach((check) => check());
  }

  /** Fecha, como "não", tudo o que está aberto: chegou algo com prazo (E317). */
  dismissAll(): void {
    this.checks.forEach((check) => check(true));
  }

  /** Aviso de um botão só, no lugar do `alert` do navegador (E276). */
  tell(message: string, matchId?: number | string | null): Promise<boolean> {
    return this.ask(message, 'OK', '', matchId);
  }

  /**
   * `dismissLabel` vazio vira um aviso de um botão só. Com `matchId`, a pergunta é sobre aquela
   * partida: fecha quando ela acaba ou muda, e o "sim" só vale enquanto for a mesma.
   */
  ask(message: string, confirmLabel: string, dismissLabel = 'Voltar', matchId?: number | string | null): Promise<boolean> {
    const stale = () => !!matchId && !!this.currentMatch && Number(this.currentMatch()) !== Number(matchId);
    if (stale()) return Promise.resolve(false);
    const host = document.body.appendChild(document.createElement('div'));
    const dialog = host.appendChild(document.createElement('app-confirm-dialog'));
    const ref = createComponent(ConfirmDialogComponent, { environmentInjector: this.injector, hostElement: dialog });
    ref.setInput('message', message);
    ref.setInput('confirmLabel', confirmLabel);
    ref.setInput('dismissLabel', dismissLabel);
    this.app.attachView(ref.hostView);
    ref.changeDetectorRef.detectChanges();
    return new Promise((resolve) => {
      let open = true;
      const close = (answer: boolean) => {
        if (!open) return;
        open = false;
        this.checks.delete(check);
        this.app.detachView(ref.hostView);
        ref.destroy();
        host.remove();
        resolve(answer);
      };
      // fora da detecção de mudanças: não se desmonta uma janela no meio dela
      const check = (dismiss?: boolean) => { if (dismiss || stale()) queueMicrotask(() => close(false)); };
      this.checks.add(check);
      ref.instance.answered.subscribe((answer) => close(answer && !stale()));
    });
  }
}

import { AfterViewInit, Directive, ElementRef, OnDestroy, inject, output } from '@angular/core';

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), select, textarea, [href], [tabindex]:not([tabindex="-1"])';

/** Janela sobre a tela: o foco entra, o Tab roda dentro, o Esc avisa e o foco volta ao sair. */
@Directive({
  selector: '[appModal]',
  standalone: true,
  host: { 'data-app-modal': '', tabindex: '-1' },
})
export class ModalKeysDirective implements AfterViewInit, OnDestroy {
  appEscape = output<void>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly previous = document.activeElement as HTMLElement | null;

  // na captura: as janelas param o keydown antes de ele chegar ao documento
  private readonly onKey = (event: KeyboardEvent) => {
    const open = document.querySelectorAll('[data-app-modal]');
    if (open[open.length - 1] !== this.host) return;
    if (event.key === 'Escape') this.appEscape.emit();
    if (event.key !== 'Tab') return;

    const items = [...this.host.querySelectorAll<HTMLElement>(FOCUSABLE)];
    const edge = event.shiftKey ? items[0] : items.at(-1);
    const active = document.activeElement;
    if (active !== edge && active !== this.host && this.host.contains(active)) return;
    event.preventDefault();
    (event.shiftKey ? items.at(-1) : items[0])?.focus();
  };

  ngAfterViewInit(): void {
    document.addEventListener('keydown', this.onKey, true);
    // o campo de texto, se houver; senão a própria janela, para o Enter não apertar um botão sem querer
    (this.host.querySelector<HTMLElement>('input') ?? this.host).focus();
  }

  ngOnDestroy(): void {
    document.removeEventListener('keydown', this.onKey, true);
    // só devolve o foco se ninguém o levou: a janela que abriu atrás desta fica com o teclado
    const active = document.activeElement;
    if (active === document.body || this.host.contains(active)) this.previous?.focus?.();
  }
}

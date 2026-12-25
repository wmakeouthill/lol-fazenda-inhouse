import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { DraftanyModalComponent } from './components/draft/draft-champion-modal';
import { DraftConfirmationModalComponent } from './components/draft/draft-confirmation-modal';
import { DraftPickBanComponent } from './components/draft/draft-pick-ban';
import { LaneSelectorComponent } from './components/lane-selector/lane-selector';
import { MatchFoundComponent } from './components/match-found/match-found';

describe('Teclado nas janelas e textos em português', () => {
  beforeEach(() => TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  }));

  /** Abre a janela já no documento: foco e teclado só existem lá. */
  function open<T>(component: new (...args: any[]) => T, inputs: Record<string, unknown>) {
    const fixture = TestBed.createComponent(component);
    document.body.appendChild(fixture.nativeElement);
    for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value);
    fixture.detectChanges();
    const screen = fixture.nativeElement as HTMLElement;
    const items = () => [...screen.querySelectorAll<HTMLElement>('button:not([disabled]), input, [tabindex="0"]')];
    const press = (key: string, from: Element = document.activeElement!) => {
      from.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
      fixture.detectChanges();
    };
    const close = () => { fixture.destroy(); screen.remove(); };
    return { fixture, screen, items, press, close };
  }

  const staysInside = ({ screen, items, press }: ReturnType<typeof open>) => {
    expect(screen.contains(document.activeElement)).withContext('o foco entra na janela').toBeTrue();
    items().at(-1)!.focus();
    press('Tab');
    expect(document.activeElement).withContext('Tab volta ao primeiro').toBe(items()[0]);
  };

  it('E129: janela de rotas prende o Tab e fecha no Esc', () => {
    const janela = open(LaneSelectorComponent, { isVisible: true });
    const fechou = spyOn(janela.fixture.componentInstance.close, 'emit');
    staysInside(janela);
    janela.press('Escape');
    expect(fechou).toHaveBeenCalledTimes(1);
    janela.close();
  });

  it('E129: janela de campeão começa na busca e fecha no Esc', () => {
    const janela = open(DraftanyModalComponent, { isVisible: true, session: { phases: [{}], currentAction: 0 } });
    const fechou = spyOn(janela.fixture.componentInstance.onClose, 'emit');
    expect((document.activeElement as HTMLElement).id).toBe('modal-champion-search');
    staysInside(janela);
    janela.press('Escape');
    expect(fechou).toHaveBeenCalledTimes(1);
    janela.close();
  });

  it('E129: confirmação prende o Tab e o Esc fecha mesmo com o foco dentro', () => {
    const janela = open(DraftConfirmationModalComponent, { isVisible: true });
    const fechou = spyOn(janela.fixture.componentInstance.closed, 'emit');
    staysInside(janela);
    janela.press('Escape');
    expect(fechou).toHaveBeenCalledTimes(1);
    janela.close();
  });

  it('E129: no aceite o Tab não sai e o Esc não recusa', () => {
    const janela = open(MatchFoundComponent, {
      isVisible: true,
      matchData: { matchId: 7, phase: 'match_found', acceptanceTimer: 30, teams: { blue: { players: [] }, red: { players: [] } } },
    });
    const recusou = spyOn(janela.fixture.componentInstance.declineMatch, 'emit');
    expect(document.activeElement?.tagName).not.toBe('BUTTON'); // Enter não aceita sem querer
    staysInside(janela);
    janela.press('Escape');
    expect(recusou).not.toHaveBeenCalled();
    janela.close();
  });

  it('E72: as rotas do draft e da confirmação estão em português', () => {
    for (const component of [DraftPickBanComponent, DraftConfirmationModalComponent]) {
      const names = ['top', 'jungle', 'mid', 'bot', 'adc', 'support', 'x']
        .map((lane) => component.prototype.getLaneDisplayName(lane).replace(/^\S+ /, ''));
      expect(names).toEqual(['Topo', 'Selva', 'Meio', 'Atirador', 'Atirador', 'Suporte', 'Sem rota']);
    }
    const busca = open(DraftanyModalComponent, { isVisible: true, session: { phases: [{}], currentAction: 0 } });
    expect([...busca.screen.querySelectorAll('.role-btn')].map((b) => b.textContent!.replace(/[^\p{L}]/gu, '')))
      .toEqual(['Todos', 'Topo', 'Selva', 'Meio', 'Atirador', 'Suporte']);
    busca.close();
    const confirmacao = open(DraftConfirmationModalComponent, { isVisible: true });
    expect(confirmacao.screen.querySelector('.header-text p')!.textContent!.trim()).toMatch(/^Verifique/);
    confirmacao.close();
  });
});

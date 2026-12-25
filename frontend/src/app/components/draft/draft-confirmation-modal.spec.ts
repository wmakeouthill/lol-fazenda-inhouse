import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { BotService } from '../../services/bot.service';
import { ChampionService } from '../../services/champion.service';
import { DraftConfirmationModalComponent } from './draft-confirmation-modal';

describe('Confirmação: quem é bot', () => {
  const isBot = (summonerName: string) =>
    DraftConfirmationModalComponent.prototype.isPlayerBot.call({ botService: new BotService() } as any, { summonerName });

  it('E05/RF12: nome de gente com "ai" ou "bot" não vira robô', () => {
    expect(['Mairon#BR1', 'Caio#BR1', 'Botelho#BR1', 'aimbot'].filter(isBot)).toEqual([]);
    expect(['Bot1', 'bot12'].filter(isBot)).toEqual(['Bot1', 'bot12']);
  });
});

describe('Confirmação: o que o jogador vê', () => {
  const eu = { gameName: 'Ana', tagLine: 'BR1', summonerName: 'Ana#BR1' };
  const champion = { id: 'Ahri', key: '103', name: 'Ahri' };
  const session = {
    id: 7,
    matchId: 7,
    actions: [{ type: 'pick', championId: '103', byPlayer: 'Ana#BR1', status: 'completed', automatic: true }],
    phases: [{ type: 'pick', championId: '103', byPlayer: 'Ana#BR1', status: 'completed', automatic: true }],
    blueTeam: [{ summonerName: 'Ana#BR1', teamIndex: 0, actions: [{ type: 'pick', championId: '103', status: 'completed' }] }],
    redTeam: [],
    teams: {
      blue: { players: [{ summonerName: 'Ana#BR1', teamIndex: 0, actions: [{ type: 'pick', championId: '103', status: 'completed' }] }] },
      red: { players: [] },
    },
  };

  function open(inputs: Record<string, unknown> = {}) {
    TestBed.configureTestingModule({
      imports: [DraftConfirmationModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const cache = new Map([['103', champion]]);
    (TestBed.inject(ChampionService) as any).championsCache = cache;
    const fixture = TestBed.createComponent(DraftConfirmationModalComponent);
    for (const [name, value] of Object.entries({ session, currentPlayer: eu, isVisible: true, ...inputs })) {
      fixture.componentRef.setInput(name, value);
    }
    fixture.detectChanges();
    const screen = fixture.nativeElement as HTMLElement;
    const button = () => screen.querySelector<HTMLButtonElement>('.btn-confirm')!;
    return { fixture, screen, button, component: fixture.componentInstance };
  }

  it('E81: quem já confirmou vê "Confirmado" e não confirma de novo', () => {
    const { fixture, button } = open({ confirmationData: { confirmations: ['Ana#BR1'] } });
    expect(button().disabled).toBeTrue();
    expect(button().textContent).toContain('Confirmado');
    fixture.destroy();
  });

  it('E71: a recusa do servidor chega com o motivo; sem motivo, frase em português', async () => {
    const { fixture, button, component } = open();
    const http = TestBed.inject(HttpTestingController);
    const respond = async (body: any, status: number) => {
      const done = component.confirmFinalDraft();
      http.expectOne((r) => r.url.endsWith('/match/7/confirm-final-draft'))
        .flush(body, { status, statusText: 'x' });
      await done;
      return component.confirmationMessage();
    };
    expect(await respond({ detail: 'Esta partida já começou.' }, 409)).toBe('Esta partida já começou.');
    expect(await respond('<html>', 502)).toBe('Não foi possível confirmar. Tente de novo.');

    const done = component.confirmFinalDraft();
    http.expectOne((r) => r.url.endsWith('/match/7/confirm-final-draft'))
      .flush({ success: true, confirmedCount: 1, totalPlayers: 10 });
    await done;
    fixture.detectChanges();
    expect(button().disabled).toBeTrue();
    fixture.destroy();
  });

  it('E128: a escolha automática também aparece marcada na confirmação', () => {
    const { fixture, screen } = open();
    expect(screen.querySelector('.team-picks')!.textContent).toContain('escolha automática');
    fixture.destroy();
  });
});


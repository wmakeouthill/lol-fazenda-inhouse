import { TestBed, ComponentFixture } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { DraftPickBanComponent } from './draft-pick-ban';
import { DraftPlayerHelpModalComponent } from './draft-player-help-modal';
import { ChampionService } from '../../services/champion.service';
import { ConfirmService } from '../confirm-dialog/confirm-dialog';
import { ElectronEventsService } from '../../services/electron-events.service';

const NAMES = Array.from({ length: 10 }, (_, i) => `Jogador ${i}#BR1`);
const ORDER = [0, 5, 1, 6, 2, 7, 3, 8, 4, 9, 0, 5, 1, 6, 2, 7, 3, 8, 4, 9];

function serverState(done: number): any {
  const actions = ORDER.map((player, index) => ({
    index,
    type: index < 10 ? 'ban' : 'pick',
    team: player < 5 ? 'blue' : 'red',
    byPlayer: NAMES[player],
    championId: index < done ? String(index + 1) : null,
    status: index < done ? 'completed' : 'pending',
  }));
  const team = (offset: number) => NAMES.slice(offset, offset + 5).map((summonerName) => ({
    summonerName, actions: actions.filter((a) => a.byPlayer === summonerName),
  }));
  return {
    matchId: 7, status: 'draft', version: done + 1, actions, phases: actions,
    currentIndex: done, currentAction: done, actionIndex: done,
    currentPlayer: done < 20 ? NAMES[ORDER[done]] : null,
    teams: {
      blue: { players: team(0), allBans: [], allPicks: [] },
      red: { players: team(5), allBans: [], allPicks: [] },
    },
    timeRemaining: 30,
  };
}

const stats = (games: number) => ({
  success: true,
  playerStatsDraft: [{ championId: 103, championName: 'Ahri', gamesPlayed: games, wins: games, losses: 0, winRate: 100 }],
  masteryChampions: [{ championId: 64, championName: 'Lee Sin', championLevel: 5, championPoints: 1000, championPointsSinceLastLevel: 0, championPointsUntilNextLevel: 0 }],
  rankedChampions: [{ championId: 64, championName: 'Lee Sin', gamesPlayed: 3, wins: 2, losses: 1, winRate: 66.7, tier: 'RANKED_SOLO_5x5' }],
});

const champions = {
  isLoaded: () => true,
  getChampionName: (id: number) => (id === 103 ? 'Ahri' : 'Lee Sin'),
  getChampionImageUrl: () => 'data:image/gif;base64,R0lGODlhAQABAAAAACw=',
};

const micro = async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); };

describe('Estatísticas do jogador (P20)', () => {
  let fixture: ComponentFixture<DraftPlayerHelpModalComponent>;
  let component: DraftPlayerHelpModalComponent;
  let http: HttpTestingController;
  let outside: HTMLButtonElement;
  let closed: number;

  const root = () => fixture.nativeElement as HTMLElement;
  const text = () => root().textContent!.replace(/\s+/g, ' ');
  const request = (name: string) => http.expectOne((r) => r.url.endsWith(`/player/stats/${encodeURIComponent(name)}`));
  const key = (init: KeyboardEventInit) => {
    const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
    (document.activeElement ?? document.body).dispatchEvent(event);
    return event;
  };

  async function open(name: string) {
    fixture.componentRef.setInput('playerName', name);
    fixture.componentRef.setInput('playerSummonerName', name);
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();
    await micro();
  }

  async function answer(name: string, body: any, status = 200) {
    request(name).flush(body, { status, statusText: 'x' });
    await micro();
    fixture.detectChanges();
  }

  function tab(label: 'mastery' | 'ranked') {
    component.setTab(label);
    fixture.detectChanges();
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [DraftPlayerHelpModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ChampionService, useValue: champions }],
    });
    http = TestBed.inject(HttpTestingController);
    outside = document.body.appendChild(document.createElement('button'));
    outside.focus();
    fixture = TestBed.createComponent(DraftPlayerHelpModalComponent);
    component = fixture.componentInstance;
    document.body.appendChild(fixture.nativeElement);
    closed = 0;
    component.closed.subscribe(() => closed++);
  });

  afterEach(() => {
    fixture.destroy();
    root().remove();
    outside.remove();
  });

  it('E235: resposta atrasada de outro jogador não entra na janela aberta', async () => {
    await open('A#BR1');
    fixture.componentRef.setInput('isVisible', false);
    fixture.detectChanges();
    await open('B#BR1');
    const late = request('A#BR1');
    await answer('B#BR1', stats(7));
    late.flush(stats(15));
    await micro();
    fixture.detectChanges();

    expect(component.playerData!.draftStats[0].gamesPlayed).toBe(7);
  });

  it('E235: erro atrasado de outro jogador também não entra', async () => {
    await open('A#BR1');
    fixture.componentRef.setInput('isVisible', false);
    fixture.detectChanges();
    await open('B#BR1');
    const late = request('A#BR1');
    late.flush('x', { status: 500, statusText: 'x' });
    await micro();

    expect(component.loading).toBeTrue();
    expect(component.errorMessage).toBe('');
    await answer('B#BR1', stats(7));
  });

  it('E241: o foco entra, o Tab roda dentro, o Esc fecha e o foco volta', async () => {
    await open('A#BR1');
    await answer('A#BR1', stats(1));
    const modal = root().querySelector('.modal-container')!;
    expect(modal.contains(document.activeElement)).withContext('foco entra').toBeTrue();

    const buttons = [...modal.querySelectorAll<HTMLElement>('button')];
    buttons.at(-1)!.focus();
    expect(key({ key: 'Tab' }).defaultPrevented).withContext('Tab na borda').toBeTrue();
    expect(document.activeElement).toBe(buttons[0]);

    key({ key: 'Escape' });
    expect(closed).toBe(1);
    fixture.componentRef.setInput('isVisible', false);
    fixture.detectChanges();
    expect(document.activeElement).toBe(outside);
  });

  it('E247: servidor fora dá mensagem em português, sem endereço', async () => {
    await open('A#BR1');
    request('A#BR1').error(new ProgressEvent('error'));
    await micro();
    fixture.detectChanges();

    expect(text()).toContain('Não foi possível falar com o servidor');
    expect(text()).not.toMatch(/http|Http failure|player\/stats/i);
  });

  it('E247: o motivo que o servidor manda continua aparecendo', async () => {
    await open('A#BR1');
    await answer('A#BR1', { success: false, error: "Sem dados para o jogador 'A#BR1'" });

    expect(text()).toContain('Sem dados para o jogador');
  });

  it('E248, E249, E250 e E252: sem ID interno, fila crua, inglês nem zeros sem sentido', async () => {
    await open('A#BR1');
    await answer('A#BR1', stats(2));
    let all = text();
    tab('mastery');
    all += text();
    expect(text()).not.toContain('Falta para o próximo');
    expect(text()).not.toContain('No nível atual');
    tab('ranked');
    all += text();

    expect(all).not.toContain('ID:');
    expect(all).not.toContain('Win Rate');
    expect(all).not.toContain('RANKED');
    expect(all).not.toContain('Desde Último');
    expect(all).toContain('Solo/Duo');
    expect(all).toContain('Taxa de vitória');
  });

  it('E252: com os números, a maestria diz o que eles são', async () => {
    const data = stats(2);
    Object.assign(data.masteryChampions[0], { championPointsSinceLastLevel: 400, championPointsUntilNextLevel: 600 });
    await open('A#BR1');
    await answer('A#BR1', data);
    tab('mastery');

    expect(text()).toMatch(/No nível atual:\s*400/);
    expect(text()).toMatch(/Falta para o próximo:\s*600/);
  });

  it('E311: o nível 7 não é o máximo; o que falta aparece sempre que houver valor', async () => {
    const data = stats(2);
    Object.assign(data.masteryChampions[0], { championLevel: 12, championPointsUntilNextLevel: 600 });
    await open('A#BR1');
    await answer('A#BR1', data);
    tab('mastery');

    expect(text()).not.toContain('Maestria Máxima');
    expect(text()).toMatch(/Falta para o próximo:\s*600/);
  });

  it('E251: o "Í" do título não sai na fonte pixelada', async () => {
    await open('A#BR1');
    const faces = [...document.styleSheets].flatMap((sheet) => {
      try { return [...sheet.cssRules]; } catch { return []; }
    }).filter((rule): rule is CSSFontFaceRule => rule instanceof CSSFontFaceRule)
      .filter((rule) => rule.style.getPropertyValue('font-family').includes('Pixel I Agudo'));

    expect(faces.length).toBe(1);
    expect(faces[0].style.getPropertyValue('unicode-range').toUpperCase()).toBe('U+CD');
    expect(getComputedStyle(root().querySelector('h2')!).fontFamily).toMatch(/^"?Pixel I Agudo/);
  });
});

describe('Draft: estatísticas abertas quando chega a hora de agir (E236)', () => {
  let fixture: ComponentFixture<DraftPickBanComponent>;
  let component: DraftPickBanComponent;
  let http: HttpTestingController;
  let events: ElectronEventsService;

  const root = () => fixture.nativeElement as HTMLElement;
  const settle = () => { fixture.detectChanges(); jasmine.clock().tick(300); fixture.detectChanges(); };
  const updated = (done: number) => { events.draftUpdated.set(serverState(done)); settle(); };
  const statsWindow = () => root().querySelector('app-draft-player-help-modal .modal-overlay');
  const openStats = () => { component.openPlayerHelpModal({ summonerName: NAMES[3] }); settle(); };

  async function create(me: number) {
    fixture = TestBed.createComponent(DraftPickBanComponent);
    component = fixture.componentInstance;
    const [gameName, tagLine] = NAMES[me].split('#');
    fixture.componentRef.setInput('currentPlayer', { gameName, tagLine, summonerName: NAMES[me], displayName: NAMES[me] });
    fixture.componentRef.setInput('matchData', serverState(0));
    settle();
    http.match((r) => r.url.endsWith('/match/7/draft-session')).forEach((r) => r.flush(serverState(0)));
    await micro();
    settle();
  }

  beforeEach(() => {
    jasmine.clock().install();
    jasmine.clock().mockDate(new Date(2027, 0, 1));
    TestBed.configureTestingModule({
      imports: [DraftPickBanComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    events = TestBed.inject(ElectronEventsService);
  });

  afterEach(() => {
    delete (window as any).electronAPI;
    fixture?.destroy();
    jasmine.clock().uninstall();
  });

  it('chegou a minha vez: a janela fecha e a escolha vem para a frente', async () => {
    await create(5);
    const opener = root().appendChild(document.createElement('button'));
    opener.focus();
    openStats();
    expect(statsWindow()).not.toBeNull();

    updated(1);

    expect(statsWindow()).toBeNull();
    expect(component.showChampionModal()).toBeTrue();
    expect(document.activeElement?.closest('app-draft-champion-modal')).withContext('o teclado vai junto').not.toBeNull();
  });

  it('aberta durante a minha vez: mostra o cronômetro e o botão de voltar', async () => {
    await create(0);
    component.showChampionModal.set(false);
    openStats();
    updated(0);
    expect(statsWindow()).withContext('o mesmo turno não a fecha').not.toBeNull();

    const bar = root().querySelector('.turn-bar')!;
    expect(bar.textContent).toContain('Sua vez');
    expect(bar.textContent).toContain(`${component.timeRemaining()}s`);

    bar.querySelector('button')!.click();
    settle();
    expect(statsWindow()).toBeNull();
    expect(component.showChampionModal()).toBeTrue();
  });

  it('fora da minha vez não há aviso de vez', async () => {
    await create(5);
    openStats();

    expect(root().querySelector('.turn-bar')).toBeNull();
  });

  const spectators = () => root().querySelector('app-spectators-modal');
  const openSpectators = () => { component.openSpectatorsModal(); settle(); };

  it('E317: chegou a minha vez: a de espectadores fecha, uma vez só por turno', async () => {
    await create(5);
    openSpectators();
    expect(spectators()).not.toBeNull();

    updated(1);
    expect(spectators()).toBeNull();
    expect(component.showChampionModal()).toBeTrue();

    openSpectators();
    updated(1);
    expect(spectators()).withContext('o mesmo turno não a fecha').not.toBeNull();
  });

  it('E317: a confirmação final fecha a de espectadores, uma vez só', async () => {
    await create(5);
    updated(19);
    openSpectators();

    updated(20);
    expect(spectators()).toBeNull();
    expect(component.showConfirmationModal()).toBeTrue();

    openSpectators();
    updated(20);
    expect(spectators()).not.toBeNull();
  });

  it('E317: aberta durante a minha vez, a de espectadores mostra o aviso e o botão de voltar', async () => {
    await create(0);
    component.showChampionModal.set(false);
    openSpectators();

    const bar = spectators()!.querySelector('.turn-bar')!;
    expect(bar?.textContent).toContain('Sua vez');
    expect(bar.textContent).toContain(`${component.timeRemaining()}s`);

    bar.querySelector('button')!.click();
    settle();
    expect(spectators()).toBeNull();
    expect(component.showChampionModal()).toBeTrue();
  });

  for (const [quando, antes, depois] of [['na minha vez', 0, 1], ['na confirmação final', 19, 20]] as const) {
    it(`E317: pergunta do app aberta por cima fecha como "não" ${quando}`, async () => {
      await create(5);
      updated(antes);
      let resposta: boolean | undefined;
      void TestBed.inject(ConfirmService).ask('Sair?', 'Sair').then((valor) => (resposta = valor));

      updated(depois);
      await micro();

      expect(resposta).toBeFalse();
      document.querySelector('app-confirm-dialog')?.parentElement?.remove();
    });
  }

  it('a confirmação final também não fica escondida atrás', async () => {
    await create(5);
    updated(19);
    openStats();

    updated(20);

    expect(statsWindow()).toBeNull();
    expect(component.showConfirmationModal()).toBeTrue();
  });
});

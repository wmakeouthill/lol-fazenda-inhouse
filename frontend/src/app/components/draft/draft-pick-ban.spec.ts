import { TestBed, ComponentFixture } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, TestRequest, provideHttpClientTesting } from '@angular/common/http/testing';
import { DraftPickBanComponent } from './draft-pick-ban';
import { ChampionService } from '../../services/champion.service';
import { ElectronEventsService } from '../../services/electron-events.service';

const NAMES = Array.from({ length: 10 }, (_, i) => `Jogador ${i}#BR1`);
const ORDER = [0, 5, 1, 6, 2, 7, 3, 8, 4, 9, 0, 5, 1, 6, 2, 7, 3, 8, 4, 9];

/** Retrato do servidor depois de `done` ações (a versão sobe 1 por ação). */
function serverState(done: number, extra: any = {}): any {
  const actions = ORDER.map((player, index) => ({
    index,
    type: index < 10 ? 'ban' : 'pick',
    team: player < 5 ? 'blue' : 'red',
    byPlayer: NAMES[player],
    championId: index < done ? String(index + 1) : null,
    status: index < done ? 'completed' : 'pending',
  }));
  const team = (offset: number) => NAMES.slice(offset, offset + 5).map((summonerName) => ({
    summonerName,
    actions: actions.filter((a) => a.byPlayer === summonerName),
  }));
  return {
    matchId: 7,
    status: 'draft',
    version: done + 1,
    actions,
    phases: actions,
    currentIndex: done,
    currentAction: done,
    actionIndex: done,
    currentPlayer: done < 20 ? NAMES[ORDER[done]] : null,
    teams: {
      blue: { players: team(0), allBans: [], allPicks: [] },
      red: { players: team(5), allBans: [], allPicks: [] },
    },
    timeRemaining: 30,
    ...extra,
  };
}

describe('Draft: estado vindo do servidor', () => {
  let fixture: ComponentFixture<DraftPickBanComponent>;
  let component: DraftPickBanComponent;
  let http: HttpTestingController;
  let events: ElectronEventsService;

  const micro = async () => { await Promise.resolve(); await Promise.resolve(); };

  /** Abre a tela e responde o retrato pedido na abertura (RF5). */
  async function create(me = 0, initial = serverState(0)) {
    fixture = TestBed.createComponent(DraftPickBanComponent);
    component = fixture.componentInstance;
    const [gameName, tagLine] = NAMES[me].split('#');
    fixture.componentRef.setInput('currentPlayer', { gameName, tagLine, summonerName: NAMES[me], displayName: NAMES[me] });
    fixture.componentRef.setInput('matchData', initial);
    settle();
    snapshots().forEach((r) => r.flush(initial));
    await micro();
  }

  function settle() {
    fixture.detectChanges();
    jasmine.clock().tick(300);
    fixture.detectChanges();
  }

  function snapshots(): TestRequest[] {
    return http.match((r) => r.url.endsWith('/match/7/draft-session'));
  }

  const updated = (state: any) => { events.draftUpdated.set({ ...state }); settle(); };
  const timer = (data: any) => { events.draftTimer.set({ matchId: 7, ...data }); settle(); };
  const index = () => component.session().currentAction;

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


  it('CA6: evento repetido não muda a tela', async () => {
    await create();
    updated(serverState(5));
    const before = component.session();
    updated(serverState(5));
    expect(component.session()).toBe(before);
  });

  it('CA7: eventos 5, 7, 6 terminam no 7 e nunca voltam', async () => {
    await create();
    const seen: number[] = [];
    for (const done of [5, 7, 6]) {
      updated(serverState(done));
      seen.push(index());
    }
    expect(seen).toEqual([5, 7, 7]);
  });

  it('CA7: o dado antigo repassado pelo app também não volta a tela', async () => {
    await create();
    updated(serverState(7));
    fixture.componentRef.setInput('matchData', serverState(3));
    settle();
    expect(index()).toBe(7);
  });

  it('CA8: cronômetro com versão maior busca o retrato e corrige', async () => {
    await create();
    timer({ version: 4, actionIndex: 3, timeRemaining: 12 });
    const pending = snapshots();
    expect(pending.length).toBe(1);
    pending[0].flush(serverState(3));
    await micro();
    expect(index()).toBe(3);
  });

  it('CA8: 3 segundos sem cronômetro também buscam o retrato', async () => {
    await create();
    jasmine.clock().tick(4100);
    expect(snapshots().length).toBe(1);
  });

  it('RF4: cronômetro de ação já passada é descartado', async () => {
    await create();
    updated(serverState(5, { timeRemaining: 40 }));
    timer({ version: 3, actionIndex: 2, timeRemaining: 2 });
    expect(component.timeRemaining()).toBeGreaterThan(30);
  });

  it('RF5: canal reaberto busca o retrato', async () => {
    await create();
    events.backendConnection.set({ connected: true, reconnected: true });
    settle();
    expect(snapshots().length).toBe(1);
  });

  it('E26: só o nome que o servidor diz é a vez', async () => {
    await create(5, serverState(0, { currentPlayer: NAMES[0], phases: serverState(1).phases }));
    // a ação 0 é do jogador 0; um byPlayer divergente não dá a vez a um segundo jogador
    updated(serverState(1, { currentPlayer: NAMES[1] }));
    expect(component.isMyTurn()).toBeFalse();
    updated(serverState(2, { currentPlayer: NAMES[5] }));
    expect(component.isMyTurn()).toBeTrue();
  });

  it('E27: recusa não marca o campeão, mostra o motivo e reabre a escolha', async () => {
    await create(0);
    const choosing = component.onanySelected({ id: 'Annie', key: '1', name: 'Annie' });
    await micro();
    expect(component.session().phases[0].championId).toBeNull();
    http.expectOne((r) => r.url.endsWith('/match/draft-action'))
      .flush({ detail: 'Campeão indisponível' }, { status: 400, statusText: 'Bad Request' });
    await choosing;
    settle();
    expect((component.session().phases[0] as any).champion).toBeUndefined();
    expect(fixture.nativeElement.querySelector('[role="alert"]')?.textContent).toContain('Campeão indisponível');
    expect(component.showChampionModal()).toBeTrue();
  });

  it('RF10: escolha feita pelo servidor aparece como automática', async () => {
    (TestBed.inject(ChampionService) as any).championsCache = new Map([['11', { id: 'Zed', key: '11', name: 'Zed' }]]);
    await create();
    const state = serverState(11);
    state.actions[10] = { ...state.actions[10], automatic: true };
    updated(state);
    expect(fixture.nativeElement.textContent).toContain('escolha automática');
  });

  it('E39: trocar o campeão usa a rota do draft com chave de repetição', async () => {
    await create(0, serverState(20));
    component.isEditingMode.set(true);
    component.currentEditingPlayer.set({ playerId: NAMES[0], phaseIndex: 10 });
    const changing = component.updatePlayerPick(NAMES[0], { id: 'Zed', key: '238', name: 'Zed' });
    const request = http.expectOne((r) => r.url.endsWith('/draft/7/changePick'));
    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();
    request.flush(serverState(20, { version: 22 }));
    await changing;
    expect(snapshots().length).toBeGreaterThan(0);
  });

  it('E41: depois de editar um pick a tela continua aceitando cliques', async () => {
    await create(0, serverState(20));
    for (let turn = 0; turn < 2; turn++) {
      component.isEditingMode.set(true);
      component.currentEditingPlayer.set({ playerId: NAMES[0], phaseIndex: 10 });
      const click = component.onanySelected({ id: 'Zed', key: '238', name: 'Zed' });
      http.expectOne((r) => r.url.endsWith('/draft/7/changePick')).flush(serverState(20, { version: 22 + turn }));
      await click;
    }
  });

  /** O servidor manda o time como número. */
  const real = (state: any) => {
    const actions = state.actions.map((a: any) => ({ ...a, team: a.team === 'blue' ? 1 : 2 }));
    return { ...state, actions, phases: actions };
  };
  const text = (selector: string) => fixture.nativeElement.querySelector(selector)?.textContent.replace(/\s+/g, ' ');
  const hangingLol = () => (window as any).electronAPI = { lcu: { getCurrentSummoner: () => new Promise(() => {}) } };
  const annie = { id: 'Annie', key: '1', name: 'Annie' };
  const action = () => http.expectOne((r) => r.url.endsWith('/match/draft-action'));

  it('E51: o clique não espera o LoL responder', async () => {
    hangingLol();
    await create(0);
    void component.onanySelected(annie);
    await micro();
    expect(action().request.body.playerId).toBe(NAMES[0]);
  });

  it('E51: pedido sem resposta solta a tela para o próximo clique', async () => {
    await create(0);
    const first = component.onanySelected(annie);
    action();
    jasmine.clock().tick(16000);
    await first;
    void component.onanySelected(annie);
    await micro();
    action();
  });

  it('E51: editar o próprio pick também não espera o LoL', async () => {
    hangingLol();
    await create(0, serverState(20));
    ([...fixture.nativeElement.querySelectorAll('button')] as HTMLButtonElement[])
      .find((b) => b.textContent!.includes('Editar Minha Seleção'))!.click();
    await micro();
    expect(component.showChampionModal()).toBeTrue();
  });

  it('E52: depois da última ação a tela de confirmação se corrige sozinha', async () => {
    await create(0, serverState(20));
    jasmine.clock().tick(4100);
    const pending = snapshots();
    expect(pending.length).toBe(1);
    pending[0].flush(serverState(20, { version: 22, confirmations: [NAMES[1]] }));
    await micro();
    expect(component.confirmationData()?.confirmations).toEqual([NAMES[1]]);
  });

  it('E154: a confirmação mostra quanto falta, pelo tempo que o servidor mandou', async () => {
    await create(0, serverState(20, { confirmationSecondsLeft: 200 }));
    expect(text('app-draft-confirmation-modal .confirmation-deadline')).toContain('3:20');
    jasmine.clock().tick(2000);
    fixture.detectChanges();
    expect(text('app-draft-confirmation-modal .confirmation-deadline')).toMatch(/3:1[89]/);
  });

  it('E146 e P19b: com a rota no servidor, o draft oferece Espectadores e abre a janela', async () => {
    await create(0, serverState(1));
    expect(text('.draft-control-buttons')).toContain('Cancelar Draft');
    expect(text('.draft-control-buttons')).toContain('Espectadores');

    ([...fixture.nativeElement.querySelectorAll('.draft-control-buttons button')] as HTMLButtonElement[])
      .find((botao) => botao.textContent!.includes('Espectadores'))!.click();
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('app-spectators-modal')).not.toBeNull();
  });

  it('E52: a marca "(Você)" continua depois que o placar é atualizado', async () => {
    await create(0, serverState(20));
    const me = () => text('app-draft-confirmation-modal .you-indicator');
    expect(me()).toContain('Você');
    updated(serverState(20, { version: 22, confirmations: [NAMES[1]] }));
    expect(me()).toContain('Você');
  });

  it('E56: o destaque é da vaga de quem está na vez, não de quem olha', async () => {
    await create(0, serverState(1));
    const slots = [...fixture.nativeElement.querySelectorAll('.pick-slot.current-turn')] as HTMLElement[];
    expect(slots.length).toBe(1);
    expect(slots[0].textContent).toContain(NAMES[5]);
  });

  it('E57: a escolha mostra jogador, time, ação e tempo reais, também na edição', async () => {
    await create(5, real(serverState(1, { timeRemaining: 17 })));
    component.showChampionModal.set(true);
    settle();
    expect(text('.current-action-text')).toContain('Banir Campeão'); // o topo da tela também
    const header = () => text('app-draft-champion-modal .modal-header');
    expect(header()).toContain('Banir Campeão');
    expect(header()).toContain(`${NAMES[5]} - Time Vermelho (Você)`);
    expect(header()).toMatch(/1[5-7]s/);

    component.showChampionModal.set(false);
    updated(real(serverState(20)));
    component.onConfirmationModalEditPick({ playerId: NAMES[0], phaseIndex: 10 });
    settle();
    expect(header()).toContain('Escolher Campeão');
    expect(header()).toContain(`${NAMES[0]} - Time Azul`);
    expect(header()).not.toContain('⏱');
  });

  it('E62: fechar no X a edição volta para a confirmação sem trocar o pick', async () => {
    await create(0, serverState(20));
    component.onConfirmationModalEditPick({ playerId: NAMES[0], phaseIndex: 10 });
    settle();
    fixture.nativeElement.querySelector('app-draft-champion-modal .modal-close-btn').click();
    settle();
    expect(component.isEditingMode()).toBeFalse();
    expect(component.showChampionModal()).toBeFalse();
    expect(component.showConfirmationModal()).toBeTrue();
    http.expectNone((r) => r.url.endsWith('/draft/7/changePick'));
  });

  it('E60: "Ir para Confirmação" só aparece depois do último pick', async () => {
    await create(0, serverState(19));
    expect(fixture.nativeElement.textContent).not.toContain('Ir para Confirmação');
    updated(serverState(20));
    expect(fixture.nativeElement.textContent).toContain('Ir para Confirmação');
  });

  const confirmations = async (count: number, version: number) => {
    events.draftConfirmationUpdate.set({ matchId: 7, confirmations: NAMES.slice(0, count), confirmedCount: count, version });
    settle();
  };

  it('E80: placar mais velho não volta a contagem de confirmados', async () => {
    await create(0, serverState(20));
    await confirmations(3, 24);
    await confirmations(2, 23);
    expect(component.confirmationData().confirmations.length).toBe(3);
    await confirmations(4, 25);
    expect(component.confirmationData().confirmations.length).toBe(4);
  });

  it('E81: fechada para olhar o draft, a confirmação não reabre por um estado novo', async () => {
    await create(0, serverState(20));
    expect(component.showConfirmationModal()).toBeTrue();
    component.onConfirmationModalClose();
    updated(serverState(20, { version: 30 }));
    expect(component.showConfirmationModal()).toBeFalse();
  });

  it('E81: fechar o seletor logo depois de abrir a edição não o reabre', async () => {
    await create(0, serverState(20));
    component.onConfirmationModalEditPick({ playerId: NAMES[0], phaseIndex: 10 });
    component.onChampionModalClose();
    settle();
    expect(component.showChampionModal()).toBeFalse();
    expect(component.isEditingMode()).toBeFalse();
  });

  it('E81: retrato pedido durante outro é pedido de novo', async () => {
    await create();
    const ask = () => (component as any).refreshSnapshot();
    void ask();
    void ask();
    const first = snapshots();
    expect(first.length).toBe(1);
    first[0].flush(serverState(2));
    await micro();
    await micro();
    expect(snapshots().length).toBe(1);
  });
});

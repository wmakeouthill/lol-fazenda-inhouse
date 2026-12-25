import { provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { of } from 'rxjs';
import { App } from './app';
import { appConfig } from './app.config';
import { ApiService } from './services/api';

const ana = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
const recusado = () => Promise.reject(new Error("Error invoking remote method 'lcu:request': Error: LCU status 400: {}"));
const historico = (...jogos: any[]) => () => Promise.resolve({ games: { games: jogos } });
const jogo = { gameId: 5, gameCreation: 5, queueId: 0, gameType: 'CUSTOM_GAME' };

describe('simular a última partida com o histórico ainda carregando (E415)', () => {
  let antes: any;

  beforeEach(async () => {
    antes = (window as any).electronAPI;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });
  afterEach(() => ((window as any).electronAPI = antes));

  function simular(respostas: (() => Promise<any>)[]) {
    (window as any).electronAPI = {
      isElectron: () => true,
      lcu: {
        getMatchHistory: () => (respostas.length > 1 ? respostas.shift()! : respostas[0])(),
        request: () => Promise.resolve({ gameId: 5, participants: Array(10).fill({}), teams: [] }),
      },
    };
    const api = TestBed.inject(ApiService);
    spyOn(api, 'isElectron').and.returnValue(true);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(of(true) as any);
    const envio = spyOn(api, 'simulateLastLcuMatch').and.returnValue(of({ success: true }) as any);
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = ana;
    const aviso = spyOn(app, 'addNotification');
    void app.simulateLastMatch();
    tick(60_000);
    discardPeriodicTasks();
    return { envio, falas: () => aviso.calls.allArgs().map((a: any[]) => a[2]) };
  }

  it('recusado e vazio, depois o jogo: simula uma vez', fakeAsync(() => {
    const { envio } = simular([recusado, historico(), historico(jogo)]);

    expect(envio.calls.count()).toBe(1);
  }));

  it('recusado até o fim: pede para tentar em instantes, sem negar o jogo', fakeAsync(() => {
    const { envio, falas } = simular([recusado]);

    expect(falas()).toEqual(['O LoL ainda está carregando o histórico. Tente de novo em instantes.']);
    expect(envio).not.toHaveBeenCalled();
  }));
});

import { TestBed } from '@angular/core/testing';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { of } from 'rxjs';
import { App } from './app';
import { appConfig } from './app.config';
import { ApiService } from './services/api';

describe('Chave da Riot pela tela (E258)', () => {
  beforeEach(async () => {
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });

  function abrir() {
    const api = TestBed.inject(ApiService);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(of(true));
    spyOn(api, 'getConfigSettings').and.returnValue(of({ settings: {}, configured: [] }));
    const salvar = spyOn(api, 'setRiotApiKey').and.returnValue(of({ success: true, message: 'ok' }));
    const app = TestBed.createComponent(App).componentInstance as any;
    const avisos: string[] = [];
    spyOn(app, 'addNotification').and.callFake((_: string, titulo: string) => avisos.push(titulo));
    return { app, salvar, avisos };
  }

  it('o botão salva a chave sem os espaços e limpa o campo', () => {
    const { app, salvar, avisos } = abrir();
    app.settingsForm.riotApiKey = '  RGAPI-ficticia  ';

    app.updateRiotApiKey();

    expect(salvar).toHaveBeenCalledOnceWith('RGAPI-ficticia');
    expect(app.settingsForm.riotApiKey).toBe('');
    expect(avisos).toEqual(['Chave Configurada']);
  });

  it('campo vazio avisa e não grava nada', () => {
    const { app, salvar, avisos } = abrir();

    app.updateRiotApiKey();

    expect(salvar).not.toHaveBeenCalled();
    expect(avisos).toEqual(['Chave Vazia']);
  });
});

import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { DraftanyModalComponent } from './draft-champion-modal';

describe('Busca de campeão', () => {
  const champions = ['Ahri', "Cho'Gath", 'Dr. Mundo', "Kai'Sa", 'Lux', 'Nunu & Willump', 'Ziggs']
    .map((name, key) => ({ id: name.replace(/\W/g, ''), key: String(key + 1), name }));

  function open() {
    TestBed.configureTestingModule({
      imports: [DraftanyModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(DraftanyModalComponent);
    const component = fixture.componentInstance;
    spyOn(component as any, 'loadanys');
    component.champions = champions as any;
    component.isVisible = true;
    component.session = { phases: [{}], currentAction: 0 } as any;
    fixture.detectChanges();
    return { fixture, component };
  }

  const found = (component: DraftanyModalComponent, term: string) => {
    component.onSearchChange(term);
    return component.filteredChampionsList.map((c) => c.name);
  };

  it('E125: o que se digita não some enquanto a tela redesenha', () => {
    jasmine.clock().install();
    jasmine.clock().mockDate(new Date(2027, 0, 1));
    const { fixture } = open();
    const input = fixture.nativeElement.querySelector('#modal-champion-search') as HTMLInputElement;
    const type = (value: string) => {
      input.value = value;
      input.dispatchEvent(new Event('input'));
    };
    type('l');
    jasmine.clock().tick(60);
    type('lux'); // a tela redesenha com as letras seguintes já digitadas
    fixture.detectChanges();
    expect(input.value).toBe('lux');
    fixture.destroy();
    jasmine.clock().uninstall();
  });

  it('E125: acha sem apóstrofo, ponto, espaço ou o "&"', () => {
    const { fixture, component } = open();
    expect(found(component, 'chogath')).toEqual(["Cho'Gath"]);
    expect(found(component, 'kai sa')).toEqual(["Kai'Sa"]);
    expect(found(component, 'drmundo')).toEqual(['Dr. Mundo']);
    expect(found(component, 'nunu willump')).toEqual(['Nunu & Willump']);
    fixture.destroy();
  });

  it('E125: reabrir não traz o texto da vez anterior', () => {
    const { fixture, component } = open();
    found(component, 'zig');
    component.ngOnChanges({ isVisible: { currentValue: true, previousValue: false } } as any);
    expect(component.searchFilter).toBe('');
    expect(component.filteredChampionsList.length).toBe(champions.length);
    fixture.destroy();
  });
});

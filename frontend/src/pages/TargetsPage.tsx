import { useState } from 'react';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { StatusBadge } from '../components/ui/AsyncState';

interface HeatCell {
  id: string;
  target: string;
  uniprot: string;
  indication: string;
  count: number;
  highestPhase: string;
  topAssets: { name: string; org: string; modality: string; phase: string }[];
}

const INDICATIONS = ['NSCLC', '乳腺癌', '胃癌/食管', '结直肠癌', '胰腺癌', '尿路上皮'] as const;

const HEATMAP_ROWS: { target: string; uniprot: string; cells: Record<string, { count: number; phase: string; modality: string[] }> }[] = [
  {
    target: 'ERBB2 (HER2)',
    uniprot: 'P04626',
    cells: {
      NSCLC: { count: 41, phase: 'Approved', modality: ['ADC', 'SmallMolecule'] },
      乳腺癌: { count: 68, phase: 'Approved', modality: ['ADC', 'Bispecific', 'SmallMolecule'] },
      '胃癌/食管': { count: 29, phase: 'Approved', modality: ['ADC', 'Bispecific'] },
      结直肠癌: { count: 14, phase: 'Phase III', modality: ['ADC', 'SmallMolecule'] },
      胰腺癌: { count: 3, phase: 'Phase I', modality: ['ADC'] },
      尿路上皮: { count: 18, phase: 'Phase III', modality: ['ADC'] },
    },
  },
  {
    target: 'TROP2',
    uniprot: 'P09758',
    cells: {
      NSCLC: { count: 26, phase: 'Phase III', modality: ['ADC'] },
      乳腺癌: { count: 34, phase: 'Approved', modality: ['ADC'] },
      '胃癌/食管': { count: 9, phase: 'Phase II', modality: ['ADC'] },
      结直肠癌: { count: 6, phase: 'Phase II', modality: ['ADC'] },
      胰腺癌: { count: 4, phase: 'Phase I/II', modality: ['ADC'] },
      尿路上皮: { count: 12, phase: 'Approved', modality: ['ADC'] },
    },
  },
  {
    target: 'KRAS G12C',
    uniprot: 'P01116',
    cells: {
      NSCLC: { count: 32, phase: 'Approved', modality: ['SmallMolecule'] },
      乳腺癌: { count: 2, phase: 'Phase I', modality: ['SmallMolecule'] },
      '胃癌/食管': { count: 5, phase: 'Phase II', modality: ['SmallMolecule'] },
      结直肠癌: { count: 21, phase: 'Approved', modality: ['SmallMolecule'] },
      胰腺癌: { count: 11, phase: 'Phase II', modality: ['SmallMolecule'] },
      尿路上皮: { count: 1, phase: 'Phase I', modality: ['SmallMolecule'] },
    },
  },
  {
    target: 'CLDN18.2',
    uniprot: 'P56856',
    cells: {
      NSCLC: { count: 1, phase: 'Phase I', modality: ['ADC'] },
      乳腺癌: { count: 0, phase: 'Preclinical', modality: [] },
      '胃癌/食管': { count: 38, phase: 'Approved', modality: ['ADC', 'Bispecific', 'CellTherapy'] },
      结直肠癌: { count: 4, phase: 'Phase I', modality: ['CellTherapy'] },
      胰腺癌: { count: 19, phase: 'Phase III', modality: ['ADC', 'CellTherapy'] },
      尿路上皮: { count: 0, phase: 'Preclinical', modality: [] },
    },
  },
];

function getCellTone(count: number): string {
  if (count >= 31) return 'bg-deep-teal text-on-deep-teal border-deep-teal';
  if (count >= 16) return 'bg-primary-90 text-primary-20 border-primary-90';
  if (count >= 5) return 'bg-light-primary-container text-light-on-primary-container border-primary-90';
  return 'bg-lab-canvas text-slate-muted border-hairline-border';
}

export function TargetsPage() {
  const [modality, setModality] = useState<string>('ALL');
  const [selectedCell, setSelectedCell] = useState<HeatCell>({
    id: 'ERBB2 (HER2)-NSCLC',
    target: 'ERBB2 (HER2)',
    uniprot: 'P04626',
    indication: 'NSCLC',
    count: 41,
    highestPhase: 'Approved',
    topAssets: [
      { name: 'DS-8201 (T-DXd)', org: '第一三共 / 阿斯利康', modality: 'ADC', phase: 'Approved' },
      { name: 'SHR-A1811', org: '恒瑞医药', modality: 'ADC', phase: 'Phase III' },
      { name: 'Zongertinib', org: '勃林格殷格翰', modality: 'SmallMolecule', phase: 'Phase III' },
    ],
  });

  return (
    <WorkbenchLayout
      title="靶点与癌种竞争格局热力图"
      subtitle="靶点 × 肿瘤适应症管线密度分布与赛道钻取"
      actions={
        <div className="hidden xl:flex items-center gap-1.5 text-[12px] text-slate-muted">
          <span>管线密度：</span>
          <span className="px-1.5 py-0.5 rounded bg-lab-canvas border border-hairline-border font-mono">0-4</span>
          <span className="px-1.5 py-0.5 rounded bg-light-primary-container border border-primary-90 font-mono text-light-on-primary-container">5-15</span>
          <span className="px-1.5 py-0.5 rounded bg-primary-90 border border-primary-90 font-mono text-primary-20">16-30</span>
          <span className="px-1.5 py-0.5 rounded bg-deep-teal font-mono text-on-deep-teal">31+</span>
        </div>
      }
    >
      {/* Modality Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex flex-wrap items-center rounded border border-hairline-border bg-lab-canvas p-0.5 gap-0.5" role="group" aria-label="药物模态筛选">
          {[
            { id: 'ALL', label: '全部模态' },
            { id: 'ADC', label: 'ADC' },
            { id: 'Bispecific', label: '双抗 / 多抗' },
            { id: 'SmallMolecule', label: '小分子靶向' },
            { id: 'CellTherapy', label: 'CAR-T / 细胞' },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setModality(item.id)}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                modality === item.id
                  ? 'bg-deep-teal text-on-deep-teal'
                  : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        <span className="text-[12px] text-slate-muted">点击热力图单元格透视该赛道在研管线</span>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6">
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-slate-ink">核心肿瘤靶点 × 适应症分布矩阵</h2>
              <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                {HEATMAP_ROWS.length} 靶点 × {INDICATIONS.length} 癌种
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead className="bg-lab-canvas border-b border-hairline-border">
                  <tr>
                    <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">靶点 / UniProt</th>
                    {INDICATIONS.map((ind) => (
                      <th key={ind} scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted text-center whitespace-nowrap">
                        {ind}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline-border">
                  {HEATMAP_ROWS.map((row) => (
                    <tr key={row.target}>
                      <td className="px-3 py-2.5 bg-panel-white border-r border-hairline-border whitespace-nowrap">
                        <div className="text-[13px] font-semibold text-slate-ink">{row.target}</div>
                        <div className="font-mono text-[12px] text-slate-muted">{row.uniprot}</div>
                      </td>
                      {INDICATIONS.map((ind) => {
                        const cell = row.cells[ind];
                        const matchesMod = modality === 'ALL' || cell.modality.includes(modality);
                        const displayCount = matchesMod ? cell.count : 0;
                        const cellId = `${row.target}-${ind}`;
                        const isSelected = selectedCell.id === cellId;
                        return (
                          <td key={ind} className="p-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                setSelectedCell({
                                  id: cellId,
                                  target: row.target,
                                  uniprot: row.uniprot,
                                  indication: ind,
                                  count: displayCount,
                                  highestPhase: displayCount > 0 ? cell.phase : '暂无',
                                  topAssets:
                                    displayCount > 0
                                      ? [
                                          { name: `${row.target.split(' ')[0]} 代表管线 A`, org: '头部药企', modality: cell.modality[0] ?? 'ADC', phase: cell.phase },
                                          { name: `${row.target.split(' ')[0]} 代表管线 B`, org: 'Biotech', modality: cell.modality[1] ?? cell.modality[0] ?? 'SmallMolecule', phase: 'Phase II' },
                                        ]
                                      : [],
                                })
                              }
                              className={`w-full py-2 px-2 rounded border flex flex-col items-center transition-colors duration-150 ease-out ${getCellTone(displayCount)} ${
                                isSelected ? 'ring-2 ring-slate-ink' : ''
                              }`}
                            >
                              <span className="font-mono text-[14px] font-semibold tabular-nums">{displayCount}</span>
                              <span className="text-[12px] whitespace-nowrap">{displayCount > 0 ? cell.phase : '—'}</span>
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </main>

        {/* Right Drilldown Panel */}
        <aside className="w-full xl:w-[380px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border p-5 flex flex-col gap-4">
          <header className="border-b border-hairline-border pb-4 flex flex-col gap-1">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[12px] text-deep-teal">{selectedCell.uniprot}</span>
              <StatusBadge label={selectedCell.highestPhase} variant="teal" />
            </div>
            <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
              {selectedCell.target} × {selectedCell.indication}
            </h2>
            <p className="text-[13px] text-slate-muted tabular-nums">当前赛道活跃管线：{selectedCell.count} 项</p>
          </header>

          <div className="flex flex-col gap-2">
            <h3 className="text-[13px] font-semibold text-slate-ink">代表性在研资产</h3>
            {selectedCell.topAssets.length === 0 ? (
              <p className="text-[13px] text-slate-muted">当前模态筛选条件下暂无在研管线。</p>
            ) : (
              <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                {selectedCell.topAssets.map((asset) => (
                  <li key={asset.name} className="p-3 flex items-center justify-between gap-2">
                    <div>
                      <div className="text-[13px] font-medium text-slate-ink">{asset.name}</div>
                      <div className="text-[12px] text-slate-muted">
                        {asset.org} · {asset.modality}
                      </div>
                    </div>
                    <StatusBadge label={asset.phase} variant="neutral" />
                  </li>
                ))}
              </ul>
            )}
          </div>

          <Link
            to="/drugs"
            className="mt-auto inline-flex items-center justify-center px-3 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
          >
            前往管线库检索该靶点 ↗
          </Link>
        </aside>
      </div>
    </WorkbenchLayout>
  );
}

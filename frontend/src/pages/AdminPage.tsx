import { CheckCircle2, Rss, Upload, X } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import {
  useAdminOverview,
  useDataSources,
  useImportArticleMutation,
  useImportRssMutation,
  useReviewDrugMutation,
} from '../hooks/usePharmQueries';

export function AdminPage() {
  const [activeTab, setActiveTab] = useState<'sources' | 'import' | 'queue'>('sources');
  const [levelFilter, setLevelFilter] = useState<string>('');
  const [notice, setNotice] = useState<string>('');

  const [articleTitle, setArticleTitle] = useState('');
  const [articleSource, setArticleSource] = useState('医药魔方');
  const [articleUrl, setArticleUrl] = useState('');
  const [articleTier, setArticleTier] = useState<'L1' | 'L2' | 'L3' | 'L4'>('L4');
  const [articleContent, setArticleContent] = useState('');
  const [articleUseLlm, setArticleUseLlm] = useState(false);

  const [rssUrl, setRssUrl] = useState('');
  const [rssSource, setRssSource] = useState('行业 RSS 快讯');
  const [rssTier, setRssTier] = useState<'L1' | 'L2' | 'L3' | 'L4'>('L4');
  const [rssOncologyOnly, setRssOncologyOnly] = useState(true);

  const adminOverviewQuery = useAdminOverview();
  const filteredSourcesQuery = useDataSources({
    collectionLevel: levelFilter || undefined,
  });

  const reviewMutation = useReviewDrugMutation();
  const articleMutation = useImportArticleMutation();
  const rssMutation = useImportRssMutation();

  const sources = levelFilter
    ? filteredSourcesQuery.data?.items ?? []
    : adminOverviewQuery.data?.sources ?? [];
  const runs = adminOverviewQuery.data?.runs ?? [];
  const pendingDrugs = adminOverviewQuery.data?.pending_drugs ?? [];

  async function handleReviewDrug(drugId: number, status: 'VERIFIED' | 'REJECTED') {
    try {
      const updated = await reviewMutation.mutateAsync({ drugId, reviewStatus: status });
      setNotice(`已完成药物「${updated.canonical_name}」(#${updated.id}) 人工复核：${updated.review_status}`);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '复核操作失败');
    }
  }

  async function handleArticleSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      const res = await articleMutation.mutateAsync({
        title: articleTitle,
        source_name: articleSource,
        url: articleUrl.trim() ? articleUrl.trim() : null,
        evidence_tier: articleTier,
        content: articleContent,
        use_llm: articleUseLlm,
      });
      setNotice(
        res.created
          ? `导入成功：文档 #${res.doc_id}，匹配药物 ${res.matched_drugs} 个，抽取终点 ${res.endpoints_inserted} 条`
          : `已跳过重复文档（doc #${res.doc_id}）`,
      );
      setArticleTitle('');
      setArticleUrl('');
      setArticleContent('');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : '导入失败');
    }
  }

  async function handleRssSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      const res = await rssMutation.mutateAsync({
        feed_url: rssUrl.trim(),
        source_name: rssSource.trim(),
        evidence_tier: rssTier,
        oncology_only: rssOncologyOnly,
      });
      setNotice(
        `RSS 抓取完成：解析 ${res.items_parsed} 条，肿瘤命中 ${res.matched_oncology} 条，新增 ${res.created} 条，跳过 ${res.skipped} 条`,
      );
      setRssUrl('');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'RSS 抓取失败');
    }
  }

  return (
    <WorkbenchLayout
      title="采集监控与人工复核台"
      subtitle="精选信源管理、同步任务流水、人工投喂与待复核药物队列"
    >
      <main className="p-4 lg:p-6 flex flex-col gap-5">
        {notice ? (
          <div className="rounded-lg bg-light-primary-container border border-primary-90 px-4 py-3 flex items-center justify-between gap-3 text-[13px] text-light-on-primary-container" role="status">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-deep-teal shrink-0" strokeWidth={1.5} />
              <span>{notice}</span>
            </div>
            <button type="button" onClick={() => setNotice('')} aria-label="关闭提示">
              <X className="w-4 h-4" strokeWidth={1.5} />
            </button>
          </div>
        ) : null}

        <div className="inline-flex items-center rounded-md border border-hairline-border bg-panel-white p-1 gap-1 self-start" role="tablist">
          {[
            { id: 'sources' as const, label: `信源与同步流水 (${sources.length})` },
            { id: 'import' as const, label: '人工投喂与 RSS 接入' },
            { id: 'queue' as const, label: `待复核药物队列 (${pendingDrugs.length})` },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-3 py-1.5 rounded text-[13px] font-medium transition-colors duration-150 ease-out ${
                activeTab === tab.id ? 'bg-deep-teal text-on-deep-teal' : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* TAB 1: Sync Runs + Data Source Registry */}
        {activeTab === 'sources' ? (
          <div className="flex flex-col gap-5">
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">近期采集任务流水</h2>
                <span className="text-[12px] text-slate-muted tabular-nums">最近 {runs.length} 条</span>
              </div>
              {adminOverviewQuery.isLoading ? (
                <TableSkeleton rows={4} cols={6} />
              ) : adminOverviewQuery.isError ? (
                <ErrorState message={adminOverviewQuery.error.message} onRetry={() => void adminOverviewQuery.refetch()} />
              ) : runs.length === 0 ? (
                <EmptyState title="暂无采集同步记录" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">任务号</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">数据源</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">拉取</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">新增</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">更新</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">事件</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">开始时间</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {runs.map((run) => (
                        <tr key={run.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">#{run.id}</td>
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{run.source_name}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge
                              label={run.status}
                              variant={
                                run.status === 'SUCCESS'
                                  ? 'teal'
                                  : run.status === 'FAILED'
                                    ? 'error'
                                    : 'warning'
                              }
                            />
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_fetched}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_inserted}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] tabular-nums">{run.records_updated}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-deep-teal font-medium tabular-nums">{run.events_generated}</td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                            {run.started_at.slice(0, 16).replace('T', ' ')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">精选肿瘤信源注册表</h2>
                <select
                  aria-label="采集级别筛选"
                  value={levelFilter}
                  onChange={(e) => setLevelFilter(e.target.value)}
                  className="rounded border border-hairline-border bg-panel-white py-1 pl-2.5 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
                >
                  <option value="">全部采集级别</option>
                  <option value="L1">L1 官方 API</option>
                  <option value="L2">L2 定期数据包</option>
                  <option value="L3">L3 公开网页 / RSS</option>
                  <option value="L4">L4 人工投喂 / 替代</option>
                </select>
              </div>

              {(levelFilter ? filteredSourcesQuery.isLoading : adminOverviewQuery.isLoading) ? (
                <TableSkeleton rows={6} cols={5} />
              ) : (levelFilter ? filteredSourcesQuery.isError : adminOverviewQuery.isError) ? (
                <ErrorState
                  message={(levelFilter ? filteredSourcesQuery.error : adminOverviewQuery.error)?.message}
                  onRetry={() => void (levelFilter ? filteredSourcesQuery.refetch() : adminOverviewQuery.refetch())}
                />
              ) : sources.length === 0 ? (
                <EmptyState title="暂无已注册信源" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">信源名称</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">梯队</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">采集级别</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">类型</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">状态</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">最近同步</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {sources.map((src) => (
                        <tr key={src.id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{src.name}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{src.tier}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-ink">{src.collection_level}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">{src.source_kind}</td>
                          <td className="px-4 py-2.5">
                            <StatusBadge label={src.is_enabled ? '已启用' : '待接入'} variant={src.is_enabled ? 'teal' : 'neutral'} />
                          </td>
                          <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                            {src.last_synced_at ? src.last_synced_at.slice(0, 16).replace('T', ' ') : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        ) : null}

        {/* TAB 2: Manual Import & RSS */}
        {activeTab === 'import' ? (
          <section className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <form onSubmit={(e) => void handleArticleSubmit(e)} className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="border-b border-hairline-border pb-3">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">人工投喂快讯 / 公众号 / 审评快照</h2>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="article-title" className="block text-[13px] font-medium text-slate-ink mb-1">文章标题 *</label>
                  <input
                    id="article-title"
                    type="text"
                    required
                    minLength={2}
                    value={articleTitle}
                    onChange={(e) => setArticleTitle(e.target.value)}
                    placeholder="如：依沃西单抗 III 期 OS 阳性"
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
                <div>
                  <label htmlFor="article-source" className="block text-[13px] font-medium text-slate-ink mb-1">来源名称</label>
                  <input
                    id="article-source"
                    type="text"
                    value={articleSource}
                    onChange={(e) => setArticleSource(e.target.value)}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="article-url" className="block text-[13px] font-medium text-slate-ink mb-1">原文链接（可选）</label>
                  <input
                    id="article-url"
                    type="url"
                    value={articleUrl}
                    onChange={(e) => setArticleUrl(e.target.value)}
                    placeholder="https://mp.weixin.qq.com/s/..."
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>
                <div>
                  <label htmlFor="article-tier" className="block text-[13px] font-medium text-slate-ink mb-1">证据等级</label>
                  <select
                    id="article-tier"
                    value={articleTier}
                    onChange={(e) => setArticleTier(e.target.value as 'L1' | 'L2' | 'L3' | 'L4')}
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  >
                    <option value="L4">L4 媒体快讯</option>
                    <option value="L3">L3 企业披露</option>
                    <option value="L2">L2 注册与顶刊</option>
                    <option value="L1">L1 官方监管</option>
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="article-content" className="block text-[13px] font-medium text-slate-ink mb-1">正文 / 核心数据片段 *</label>
                <textarea
                  id="article-content"
                  rows={4}
                  required
                  minLength={5}
                  value={articleContent}
                  onChange={(e) => setArticleContent(e.target.value)}
                  className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-[13px] text-slate-muted cursor-pointer">
                  <input
                    type="checkbox"
                    checked={articleUseLlm}
                    onChange={(e) => setArticleUseLlm(e.target.checked)}
                    className="rounded border-hairline-border text-deep-teal"
                  />
                  <span>调用 LLM 抽取中文要点与 OS / PFS / ORR</span>
                </label>
                <button
                  type="submit"
                  disabled={articleMutation.isPending}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 disabled:opacity-50"
                >
                  <Upload className="w-4 h-4" strokeWidth={1.5} />
                  <span>{articleMutation.isPending ? '提交中...' : '导入图谱'}</span>
                </button>
              </div>
            </form>

            <form onSubmit={(e) => void handleRssSubmit(e)} className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col justify-between gap-4">
              <div className="flex flex-col gap-4">
                <div className="border-b border-hairline-border pb-3">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">标准 RSS / Atom 订阅拉取</h2>
                </div>

                <div>
                  <label htmlFor="rss-url" className="block text-[13px] font-medium text-slate-ink mb-1">RSS / Atom XML 地址 *</label>
                  <input
                    id="rss-url"
                    type="url"
                    required
                    minLength={8}
                    value={rssUrl}
                    onChange={(e) => setRssUrl(e.target.value)}
                    placeholder="https://www.fiercebiotech.com/rss/xml"
                    className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="rss-source" className="block text-[13px] font-medium text-slate-ink mb-1">信源名称</label>
                    <input
                      id="rss-source"
                      type="text"
                      value={rssSource}
                      onChange={(e) => setRssSource(e.target.value)}
                      className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                    />
                  </div>
                  <div>
                    <label htmlFor="rss-tier" className="block text-[13px] font-medium text-slate-ink mb-1">证据等级</label>
                    <select
                      id="rss-tier"
                      value={rssTier}
                      onChange={(e) => setRssTier(e.target.value as 'L1' | 'L2' | 'L3' | 'L4')}
                      className="w-full rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px]"
                    >
                      <option value="L4">L4 媒体快讯</option>
                      <option value="L3">L3 企业官网披露</option>
                    </select>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-hairline-border">
                <label className="inline-flex items-center gap-2 text-[13px] text-slate-muted cursor-pointer">
                  <input
                    type="checkbox"
                    checked={rssOncologyOnly}
                    onChange={(e) => setRssOncologyOnly(e.target.checked)}
                    className="rounded border-hairline-border text-deep-teal"
                  />
                  <span>仅导入命中肿瘤关键词的文章</span>
                </label>
                <button
                  type="submit"
                  disabled={rssMutation.isPending}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-slate-ink text-on-deep-teal text-[13px] font-medium hover:bg-slate-muted disabled:opacity-50"
                >
                  <Rss className="w-4 h-4" strokeWidth={1.5} />
                  <span>{rssMutation.isPending ? '抓取中...' : '立即抓取导入'}</span>
                </button>
              </div>
            </form>
          </section>
        ) : null}

        {/* TAB 3: Pending Drug Review Queue */}
        {activeTab === 'queue' ? (
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">待人工复核药物与代号队列</h2>
            </div>

            {adminOverviewQuery.isLoading ? (
              <TableSkeleton rows={5} cols={4} />
            ) : adminOverviewQuery.isError ? (
              <ErrorState message={adminOverviewQuery.error.message} onRetry={() => void adminOverviewQuery.refetch()} />
            ) : pendingDrugs.length === 0 ? (
              <EmptyState title="当前暂无待复核药物" description="所有已入库抗癌药均已完成别名归并与人工确认。" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">编号</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">药物名称 / 代号</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">推断模态</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">最高阶段</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">审核操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {pendingDrugs.map((drug) => (
                      <tr key={drug.id} className="hover:bg-lab-canvas">
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">#{drug.id}</td>
                        <td className="px-4 py-2.5">
                          <Link to={`/drugs/${drug.id}`} className="text-[13px] font-medium text-deep-teal hover:underline">
                            {drug.canonical_name}
                          </Link>
                        </td>
                        <td className="px-4 py-2.5 text-[13px]">{drug.modality}</td>
                        <td className="px-4 py-2.5 text-[13px]">{drug.highest_phase ?? '—'}</td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={reviewMutation.isPending}
                              onClick={() => void handleReviewDrug(drug.id, 'VERIFIED')}
                              className="px-2.5 py-1 rounded bg-deep-teal text-on-deep-teal text-[12px] font-medium hover:bg-primary-40 disabled:opacity-50"
                            >
                              确认有效
                            </button>
                            <button
                              type="button"
                              disabled={reviewMutation.isPending}
                              onClick={() => void handleReviewDrug(drug.id, 'REJECTED')}
                              className="px-2.5 py-1 rounded bg-panel-white text-error-30 border border-error-90 text-[12px] font-medium hover:bg-error-95 disabled:opacity-50"
                            >
                              标记剔除
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ) : null}
      </main>
    </WorkbenchLayout>
  );
}

import { lazy, Suspense, useState } from "react";
import { NavLink, Route, Routes, useLocation, Link, Navigate } from "react-router-dom";
import { Menu, X } from "lucide-react";
import { Loading } from "./components/UI";
import Overview from "./pages/Overview";
import Explorer from "./pages/Explorer";
const TextExplorer = lazy(() => import("./pages/TextExplorer"));
const Analytics = lazy(() => import("./pages/Analytics"));
// Keep the explorer implementation available without exposing database screens.
const SHOW_DATABASE_EXPLORERS = false;
const groups = [
  {name: "概览", items: [{path: "/", name: "数据总览"}]},
  {name: "数据", hidden: !SHOW_DATABASE_EXPLORERS, items: [
    {path: "/accounts", name: "账号数据库"}, {path: "/videos", name: "视频数据库"},
    {path: "/comments", name: "评论数据库"}, {path: "/danmaku", name: "弹幕数据库"},
  ]},
  {name: "分析", items: [
    {path: "/descriptive", name: "描述统计"}, {path: "/correlation", name: "相关性分析"},
    {path: "/comparison", name: "对比分析"}, {path: "/trends", name: "时间趋势"},
    {path: "/engagement", name: "传播与互动分析"}, {path: "/text", name: "评论与弹幕分析"},
    {path: "/quality", name: "数据质量"},
  ]},
];
export default function App() {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  return <div className="app-shell">
    {open && <div className="sidebar-backdrop" onClick={() => setOpen(false)} />}
    <aside className={`sidebar ${open ? "open" : ""}`}>
      <Link className="app-title" to="/" onClick={() => setOpen(false)}>短视频数据分析</Link>
      <button className="mobile-close icon-btn" aria-label="关闭导航" onClick={() => setOpen(false)}><X size={18}/></button>
      <p className="sidebar-caption">B站游戏短视频</p>
      <nav aria-label="主导航">{groups.filter(g => !g.hidden).map(g => <div className="nav-group" key={g.name}>
        <span className="nav-label">{g.name}</span>
        {g.items.map(i => <NavLink key={i.path} to={i.path} end={i.path === "/"} onClick={() => setOpen(false)}>{i.name}</NavLink>)}
      </div>)}</nav>
    </aside>
    <div className="main-shell">
      <header className="topbar">
        <button className="icon-btn mobile-menu" aria-label="打开导航" onClick={() => setOpen(true)}><Menu size={20}/></button>
      </header>
      <main className="content" key={location.pathname}>
        <Suspense fallback={<Loading/>}><Routes>
          <Route path="/" element={<Overview/>}/>
          <Route path="/insights" element={<Navigate to={`/${location.search}`} replace/>}/>
          <Route path="/research" element={<Navigate to="/" replace/>}/>
          <Route path="/collection" element={<Navigate to="/" replace/>}/>
          <Route path="/accounts" element={SHOW_DATABASE_EXPLORERS ? <Explorer kind="accounts"/> : <Navigate to={`/${location.search}`} replace/>}/>
          <Route path="/videos" element={SHOW_DATABASE_EXPLORERS ? <Explorer kind="videos"/> : <Navigate to={`/${location.search}`} replace/>}/>
          <Route path="/comments" element={SHOW_DATABASE_EXPLORERS ? <TextExplorer kind="comments"/> : <Navigate to={`/text${location.search}`} replace/>}/>
          <Route path="/danmaku" element={SHOW_DATABASE_EXPLORERS ? <TextExplorer kind="danmaku"/> : <Navigate to={`/text${location.search}`} replace/>}/>
          {["descriptive","correlation","comparison","trends","engagement","text","quality"].map(module => <Route key={module} path={`/${module}`} element={<Analytics module={module}/>}/>) }
          <Route path="*" element={<div className="state"><h1>页面未找到</h1><Link to="/">返回数据总览</Link></div>}/>
        </Routes></Suspense>
      </main>
    </div>
  </div>;
}

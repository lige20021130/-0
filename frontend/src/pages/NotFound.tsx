import { Home, Orbit } from 'lucide-react';
import { Link } from 'react-router-dom';

export default function NotFound() {
  return (
    <div className="page-hero p-8 md:p-10">
      <div className="relative z-10 mx-auto flex max-w-3xl flex-col items-center text-center">
        <div className="flex h-24 w-24 items-center justify-center rounded-[2rem] bg-white/80 text-[#0f8a72] shadow-[0_20px_45px_rgba(30,43,39,0.1)]">
          <Orbit className="h-10 w-10" />
        </div>
        <div className="display-title mt-8 text-7xl font-semibold text-[#1e2b27] md:text-8xl">404</div>
        <div className="display-title mt-3 text-3xl font-semibold text-[#1e2b27]">这条路由没有接入当前控制台</div>
        <p className="mt-4 max-w-xl text-base leading-8 text-[#5a6963]">
          可能是地址输入错误，或者页面仍未在前端注册。返回首页后可以从左侧导航重新进入系统主路径。
        </p>
        <Link to="/" className="app-button app-button-primary mt-8">
          <Home className="h-4 w-4" />
          返回总览
        </Link>
      </div>
    </div>
  );
}

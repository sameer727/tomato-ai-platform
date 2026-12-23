#pragma once
void prop(string m,float a,float fl,V p,float){
 T H=move(p+V{.009f,.56f+fl*.067f,.13f})*rz(.13f*sin(3*a))*ry(-.32f+.237f*sin(2*a));
 if(m=="routing"){
    T L=H*rz(-.125f*sin(3*a))*ry(.58f*sin(2*a));
    rod(L,{-.27f,0,0},{.26f,0,0},.083f,blue);
    rod(L,{.122f,.17f,0},{.289f,0,0},.08f,blue);
    rod(L,{.122f,-.17f,0},{.289f,0,0},.08f,blue);
    ball(L,{-.35f,0,0},.075f,gold);
 }else if(m=="budget"){
   H=H*ry(3*a);
   for(float side:{-1.f,1.f}){
    T G=H*ry(side>0?0.f:PI);
    ell(G,{},{.381f,.381f,.063f},gold,1,48);
    ell(G,{0,0,.057f},{.337f,.337f,.021f},yellow,1,48);
    for(auto h:{.179f,.084f})rod(G,{-.146f,h,.078f},{.146f,h,.078f},.024f,cream);
    tube(G,{0,.171f,.078f},{.15f,-.013f,.078f},{-.110f,-.017f,.078f},.027f,cream);
    rod(G,{-.11f,-.017f,.078f},{.078f,-.202f,.078f},.025f,cream);
   }
 }else if(m=="cache"){
    for(int i=0;i<3;i++){
     T L=H*move({0,(i-1)*(.217f+.058f*sin(3*a))+.064f,.02f})*ry(.51f*sin(a)-.34f+i*.13f)*rx(.22f);
     roundbox(L,{},{.286f,.076f,.286f},.047f,i==0?blue:i==1?Mat(0x48cbaa):Mat(0x99de38));
     ball(L,{.165f,0,.287f},.03f,whitehot);
    }
 }else if(m=="guardrails"){
   for(int i:{0,1}){
     T L=H*move({0,.081f,.046f*i});
     float k=i?.84f:1;
     grid(32,16,L,i?blue:cream,[=](float x,float y){
       float v=x*2-1;
       return V{v*.353f*k,k*mix(-.455f+.303f*(v*v),.422f-.152f*abs(v),y),(.045f+.096f*sin(PI*y))*(1-.52f*v*v)};
     },false);
   }
   rod(H,{-.158f,.084f,.187f},{-.036f,-.016f,.2f},.04f,cream);rod(H,{-.036f,-.016f,.20f},{.138f,.192f,.18f},.04f,cream);
 }else if(m=="evals"||m=="prompts"){
   roundbox(H,{0,.065f,0},{.317f,.402f,.059f},.038f,blue);
   roundbox(H,{0,.048f,.056f},{.277f,.331f,.03f},.025f,cream);
   roundbox(H,{0,.383f,.072f},{.111f,.062f,.04f},.03f,gold);
   if(m=="evals"){
     for(int i=0;i<3;i++){
      float h=.062f+.048f*i+.062f*wave(3*a-1.4f*i);
      roundbox(H,{-.155f+.155f*i,h-.198f,.096f},{.052f,h,.022f},.019f,i==1?gold:blue);
     }
   }else{
    for(int i=0;i<4;i++){
     float length=(i==3?.19f:.358f)*(.62f+.38f*wave(2*a-1.27f*i));
     rod(H,{-.173f,.228f-i*.112f,.092f},{-.173f+length,.228f-i*.112f,.092f},.024f,blue);
    }
   }
 }else if(m=="traces"){
   T G=H*rz(.44f*sin(a));
   V nodes[4]={{0,.42f,.08f},{-.27f,.123f,.08f},{.27f,.123f,.08f},{0,-.18f,.08f}};
   rod(G,nodes[0],nodes[1],.028f,blue);rod(G,nodes[1],nodes[3],.028f,blue);rod(G,nodes[0],nodes[2],.028f,blue);
   rod(G,nodes[3],nodes[2],.028f,blue);
   for(int i=0;i<4;i++)ball(G,nodes[i],.082f+.04f*wave(3*a-i*1.6f),i%2?gold:blue);
 }else if(m=="teams"){
   for(int i=-1;i<=1;i++){
     T N=H*move({.25f*i,.05f+.12f*cos(2*a+1.5f*i),i==0?.09f:0.f});
     auto dye=i<0?blue:i==0?yellow:leaf;
     ball(N,{0,.16f,0},.124f,dye);ell(N,{0,-.093f,0},{.163f,.114f,.126f},dye);
   }
 }else if(m=="playground"||m=="thinking"){
   for(int k=0;k<3;k++){
     float f=a*2+TAU*k/3.f;
     V pos={1.621f*cos(f),1.99f+1.46f*abs(sin(f)),.29f};
     if(m=="thinking")pos={(k-1)*.33f,3.45f+.131f*sin(4*a+k*1.52f),.43f};
     ball({},pos,.134f+.018f*sin(2*f),k==0?gold:k==1?Mat(0x7551ee,.22,.22):Mat(0x23cbbc,.29,.29),26);
   }
 }
}

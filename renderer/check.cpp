#include <cstdint>
#include <cstdio>
#include <vector>
#include <string>
#include <fstream>
#include <set>
#include <algorithm>
#include <stdexcept>
extern "C" {
struct WebPData{ const uint8_t* bytes; size_t size; };
void* WebPAnimDecoderNewInternal(const WebPData*, const void*, int);
int WebPAnimDecoderHasMoreFrames(const void*);
int WebPAnimDecoderGetNext(void*,uint8_t**,int*);
void WebPAnimDecoderDelete(void*);
}
int main(int argc,char**argv){
 puts("name,width,height,frames,duration_ms,unique_frames,alpha_corner_clear,min_solid_margin_px,loop_forever,bytes");
 for(int i=1;i<argc;i++){
  std::string file(argv[i]); if(file.find("-still.")!=std::string::npos)continue;
  std::ifstream f(argv[i],std::ios::binary); std::vector<uint8_t>d((std::istreambuf_iterator<char>(f)),{});
  auto u24=[&](int x){return int(d.at(x))+256*d.at(x+1)+65536*d.at(x+2);};
  if (d.size()<50||std::string((char*)d.data()+12,4)!="VP8X"||std::string((char*)d.data()+30,4)!="ANIM") throw std::runtime_error(file);
  int w=u24(24)+1,h=u24(27)+1,count=0,last=0,edge=100000;
  WebPData blob{d.data(),d.size()}; auto dec=WebPAnimDecoderNewInternal(&blob,nullptr,0x0107);
  if(!dec) throw std::runtime_error("decoder");
  std::set<uint64_t>hashes;
  bool clear=true,loop=d[42]==0&&d[43]==0;
  while(WebPAnimDecoderHasMoreFrames(dec)){
   uint8_t*p;int t;
   if(!WebPAnimDecoderGetNext(dec,&p,&t)||t<=last)throw std::runtime_error(file);
   count++; last=t;
   uint64_t hash=0;
   for(int y=0;y<h;y++)for(int x=0;x<w;x++){
     const uint8_t *v=p+4*(w*y+x);
     if(v[3]>160)edge=std::min({edge,x,w-x-1,y,h-y-1});
     if((x==0||x==w-1)&&(y==0||y==h-1)&&v[3]!=0)clear=false;
     if((x%7)==0&&(y%5)==0)hash=(hash*1099511628211ULL)^(v[0]+256u*v[1]+65536u*v[2]+16777216u*v[3]);
   }
   hashes.insert(hash);
  }
  WebPAnimDecoderDelete(dec);
  auto name=file.substr(file.find_last_of("/")+1);name=name.substr(0,name.find('.'));
  printf("%s,%d,%d,%d,%d,%d,%s,%d,%s,%zu\n",name.c_str(),w,h,count,last,(int)hashes.size(),clear?"yes":"no",edge,loop?"yes":"no",d.size());fflush(stdout);
  if(count!=(w==816?120:w==352?80:100)||abs(last-4000)>1||hashes.size()!=size_t(count)||!clear||edge<1||!loop)fprintf(stderr,"Review %s\n",name.c_str());
 }
}
